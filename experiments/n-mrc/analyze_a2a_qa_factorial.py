"""Exact flow/barrier times; passive wait integrals are NOT application wall time."""
import argparse
from collections import Counter,defaultdict
import csv
import json
import re
import struct
from pathlib import Path
from analyze_mrc_glb_conflict import row

def percentile(v,p):return sorted(v)[int((len(v)-1)*p)] if v else 0
def mask_sum(values,bit):return sum(v for m,v in enumerate(values) if m&bit)
def read(log):
    flows={};qas={};pfcs=[];pfcbins=[];idle=[];idlebins=[];waitbins=[];edges=defaultdict(list);meta={};fibs={};data=[];retx=None
    for l in log.open():
        l=l.lstrip('.');tag=l.split(' ',1)[0]
        if l.startswith('New: '):retx=int(re.search(r'Rtx: (\d+)',l)[1])
        if tag not in ('A2aFlow','A2aLastQa','AuditPfc','AuditPfcBin','A2aNicIdle','A2aNicIdleBin',
            'A2aWaitBin','A2aPfcEdge','RoceDiag','SharedBufferDiag','NsccDiag','ConflictCompletion','A2aAuditLimits',
            'ConflictFib','AuditDataBin','MrcTransportDiag','ConflictNsccConfig'):continue
        r=row(l)
        if tag=='A2aFlow':
            for k in ('masks','post_masks'):r[k]=[int(v) for v in r[k].strip(',').split(',')]
            assert r['flow_id'] not in flows;flows[r['flow_id']]=r
        elif tag=='A2aLastQa':
            r['masks']=[int(v) for v in r['masks'].strip(',').split(',')];qas[r['flow_id']]=r
        elif tag=='AuditPfc':pfcs.append(r)
        elif tag=='AuditPfcBin':pfcbins.append(r)
        elif tag=='A2aNicIdle':idle.append(r)
        elif tag=='A2aNicIdleBin':idlebins.append(r)
        elif tag=='A2aWaitBin':waitbins.append(r)
        elif tag=='A2aPfcEdge' and r['stage']=='received' and r['pg']==3:edges[r['port']].append(r)
        elif tag=='ConflictFib':fibs[r['leaf'],r['index']]=r['spine']
        elif tag=='AuditDataBin':data.append(r)
        else:meta[tag]=r
    assert set(flows)==set(range(1,68225))
    rounds=[];critical=[]
    for rnd in range(4):
        fs=[flows[i] for i in range(rnd*16256+1,(rnd+1)*16256+1)]
        start=0 if not rnd else rounds[-1]['finish_ps'];end=max(f['finish_ps'] for f in fs)
        roots=[flows[rnd*16256+src*127+i+1] for src in range(128) for i in range(8)]
        assert all(f['start_ps']==start for f in roots)
        for f in fs:
            i=(f['flow_id']-1)%127
            assert f['size']==528416
            if i>=8:assert f['start_ps']==flows[f['flow_id']-8]['finish_ps']
        fcts=[(f['finish_ps']-f['start_ps'])/1e6 for f in fs]
        rounds.append(dict(round=rnd+1,start_ps=start,finish_ps=end,cct_us=(end-start)/1e6,
            completed=len(fs),barrier_roots=1024,mean_fct_us=sum(fcts)/len(fcts),p99_fct_us=percentile(fcts,.99),
            max_fct_us=max(fcts),QA=sum(f['qa'] for f in fs),MD=sum(f['md'] for f in fs),cut_bytes=sum(f['cut_bytes'] for f in fs)))
        for f in fs:
            if f['finish_ps']!=end:continue
            q=qas.get(f['flow_id']);info=dict(flow=f,last_qa=q,round=rnd+1)
            lane=[];pre=f
            while True:
                lane.append(dict(flow_id=pre['flow_id'],src=pre['src'],dst=pre['dst'],
                    start_ps=pre['start_ps'],finish_ps=pre['finish_ps'],qa=pre['qa'],md=pre['md'],
                    cut_bytes=pre['cut_bytes'],cwnd_alone_us=pre['masks'][1]/1e6,
                    qa_post_cwnd_alone_us=pre['post_masks'][1]/1e6,
                    qa_post_other_data_us=pre['qa_post_other_data_ps']/1e6,
                    qa_post_ordinary_MD=pre['qa_post_MD'],last_qa=qas.get(pre['flow_id'])))
                if (pre['flow_id']-1)%127<8:break
                pre=flows[pre['flow_id']-8]
            lane.reverse()
            assert sum(x['finish_ps']-x['start_ps'] for x in lane)==end-start
            info['critical_lane']=lane
            if q:
                interleaf=f['src']//16!=f['dst']//16
                stable=fibs.get((f['src']//16,q['stable_index'])) if interleaf else 'local'
                actual=fibs.get((f['src']//16,q['actual_index'])) if interleaf else 'local'
                info.update(stable_spine=stable,actual_spine=actual)
                complete=meta['A2aAuditLimits']['pfc_edges_total']==meta['A2aAuditLimits']['pfc_edges_emitted']
                if not interleaf or actual is None or not complete:
                    info.update(physical_port=None,paused_at_first_cwnd_idle=None,
                        pfc_state_evidence='local_or_unknown_mapping_or_truncated_history')
                    critical.append(info);continue
                port=f'US{actual}->LS_{f["dst"]//16}(0)'
                timeline=edges[port];point=q['first_cwnd_idle_ps'];state=False;last_resume=0
                for e in timeline:
                    if e['time_ps']>point:break
                    state=bool(e['pause'])
                    if not state:last_resume=e['time_ps']
                info.update(physical_port=port,paused_at_first_cwnd_idle=state if point else None,
                    last_actual_resume_before_cwnd_idle_ps=last_resume if point else None)
            critical.append(info)
    fore=[f for f in flows.values() if not f['background']];bg=[f for f in flows.values() if f['background']]
    assert len(fore)==65024 and len(bg)==3200
    # Existing CM parser uses stof even though event times are uint64_t ps.
    # Preserve its realized float32 time; do not silently change frozen input semantics.
    for f in bg:
        submitted=(100*(1+(f['flow_id']-65025)//8))*1000000
        realized=int(struct.unpack('f',struct.pack('f',submitted))[0])
        assert f['start_ps']==realized and f['size']==65536
    # Exact active foreground concurrency, with completion before start at ties.
    for src in range(128):
        events=sorted((t,d) for f in fore if f['src']==src for t,d in ((f['start_ps'],1),(f['finish_ps'],-1)))
        count=peak=0
        for _,delta in events:count+=delta;peak=max(peak,count)
        assert count==0 and peak==8,(src,peak)
    waits=[sum(f['masks'][m] for f in fore) for m in range(32)]
    posts=[sum(f['post_masks'][m] for f in fore) for m in range(32)]
    fcts=[(f['finish_ps']-f['start_ps'])/1e6 for f in fore];bfcts=[(f['finish_ps']-f['start_ps'])/1e6 for f in bg]
    directions={}
    for direction in ('nic-leaf','leaf-nic','leaf-spine','spine-leaf'):
        ps=[r for r in pfcs if r['direction']==direction]
        directions[direction]={k:sum(r[k] for r in ps) for k in ('episodes','paused_ps','blocked_ps')}
    result=dict(cct_us=rounds[-1]['finish_ps']/1e6,completed=65024,background_completed=3200,
        mean_fct_us=sum(fcts)/len(fcts),p99_fct_us=percentile(fcts,.99),max_fct_us=max(fcts),
        QA=sum(f['qa'] for f in fore),MD=sum(f['md'] for f in fore),qa_cut_bytes=sum(f['cut_bytes'] for f in fore),
        cwnd_alone_us=waits[1]/1e6,qa_post_cwnd_alone_us=posts[1]/1e6,
        qa_post_other_data_us=sum(f['qa_post_other_data_ps'] for f in fore)/1e6,
        qa_post_ordinary_MD=sum(f['qa_post_MD'] for f in fore),
        psn_us=mask_sum(waits,2)/1e6,source_pfc_us=mask_sum(waits,4)/1e6,nic_busy_us=mask_sum(waits,8)/1e6,
        actual_pending_nic_idle_us=sum(r['pending_idle_ps'] for r in idle)/1e6,
        background_mean_fct_us=sum(bfcts)/len(bfcts),background_p99_fct_us=percentile(bfcts,.99),
        fabric_blocked_us=sum(r['blocked_ps'] for r in pfcs if r['kind']=='fabric')/1e6,
        fabric_paused_us=sum(r['paused_ps'] for r in pfcs if r['kind']=='fabric')/1e6,
        business_finish_us=max(f['finish_ps'] for f in flows.values())/1e6,
        retransmissions=retx,pfc_by_direction=directions,
        roce=meta['RoceDiag'],buffer=meta['SharedBufferDiag'])
    assert retx is not None
    return dict(metrics=result,rounds=rounds,critical=critical,flows=flows,qas=qas,
        pfcbins=pfcbins,idlebins=idlebins,waitbins=waitbins,data=data,metadata=meta)

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();out=args.root
    all_results={}
    for label in ('S','G','S-no-cut','G-no-cut'):
        all_results[label]=read(out/label/'logout.log');print('analyzed '+label,flush=True)
    common_bins=int(min(r['metrics']['cct_us'] for r in all_results.values())//100)
    for label,r in all_results.items():
        common_us=common_bins*100
        cohort=[f for f in r['flows'].values() if f['background'] and f['start_ps']<common_us*1e6]
        fc=[(f['finish_ps']-f['start_ps'])/1e6 for f in cohort]
        r['common']=dict(end_us=common_us,background_cohort=len(cohort),background_mean_fct_us=sum(fc)/len(fc),
            background_p99_fct_us=percentile(fc,.99),
            fabric_blocked_us=sum(x['blocked_ps'] for x in r['pfcbins'] if x['kind']=='fabric' and x['bin']<common_bins)/1e6,
            actual_pending_nic_idle_us=sum(x['ps'] for x in r['idlebins'] if x['bin']<common_bins)/1e6,
            cwnd_alone_us=sum(x['ps'] for x in r['waitbins'] if x['bin']<common_bins and x['mask']==1)/1e6)
        r['common']['pfc_by_direction']={direction:{
            'episodes':sum(x['xoff'] for x in r['pfcbins'] if x['direction']==direction and x['bin']<common_bins),
            'paused_us':sum(x['paused_ps'] for x in r['pfcbins'] if x['direction']==direction and x['bin']<common_bins)/1e6,
            'blocked_us':sum(x['blocked_ps'] for x in r['pfcbins'] if x['direction']==direction and x['bin']<common_bins)/1e6}
            for direction in ('nic-leaf','leaf-nic','leaf-spine','spine-leaf')}
        # Exact times for every QP; no per-packet data retained in analysis output.
        with (out/f'{label}_qp.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=('flow_id','src','dst','background','start_ps','finish_ps','size','qa','md','cut_bytes'),
                extrasaction='ignore',lineterminator='\n');w.writeheader();w.writerows(r['flows'].values())
        r['qa_affected_examples']=sorted((dict(flow=f,last_qa=r['qas'].get(f['flow_id'])) for f in r['flows'].values() if not f['background'] and f['post_masks'][1]),
            key=lambda x:x['flow']['post_masks'][1],reverse=True)[:8]
        for key in ('flows','qas','pfcbins','idlebins','waitbins','data'):r.pop(key)
    def contrast(times):
        jg=times['G']-times['G-no-cut'];js=times['S']-times['S-no-cut']
        return dict(J_G_us=jg,J_S_us=js,I_QA_us=jg-js,normal_G_minus_S_us=times['G']-times['S'])
    contrasts=[dict(scope='total',**contrast({k:r['metrics']['cct_us'] for k,r in all_results.items()}))]
    for rnd in range(4):contrasts.append(dict(scope=f'round{rnd+1}',**contrast({k:r['rounds'][rnd]['cct_us'] for k,r in all_results.items()})))
    (out/'analysis.json').write_text(json.dumps(dict(cells=all_results,contrasts=contrasts),indent=2)+'\n')
    for name,rs in [('contrasts',contrasts),('results',[dict(cell=k,**{a:b for a,b in r['metrics'].items() if not isinstance(b,dict)}) for k,r in all_results.items()])]:
        with (out/f'{name}.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rs[0]),lineterminator='\n');w.writeheader();w.writerows(rs)
    print(json.dumps(contrasts),flush=True)
if __name__=='__main__':main()
