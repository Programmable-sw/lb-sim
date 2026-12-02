"""Read-only phase analysis; never invokes a simulator or changes raw evidence."""
import argparse,csv,gzip,json,re
from collections import Counter,defaultdict
from pathlib import Path
from run_alternating_groups import phase_paths,sha,BINARY,BASE
from analyze_mrc_glb_conflict import row

def analyze(root):
    a=json.load(gzip.open(root/'analysis.json.gz','rt'))
    flows=json.loads((root/'flows.json').read_text())
    manifest=json.loads((root/'manifest.json').read_text())
    assert manifest['binary_sha256']==json.loads(BASE.read_text())['binary_sha256']==sha(BINARY)
    for name,digest in manifest['artifact_sha256'].items():assert sha(root/name)==digest,name
    queue=defaultdict(Counter);service=defaultdict(Counter)
    for line in gzip.open(root/'port_and_final.log.gz','rt'):
        if line.startswith('DualService '):
            r=row(line);match=re.fullmatch(r'US(\d+)->LS_4\(0\)',r['port'])
            if match:service[int(r['bin'])//80,int(match[1])][int(r['background'])]+=r['bytes']
        if not line.startswith('DualQueue '):continue
        r=row(line);s=int(re.fullmatch(r'US(\d+)->LS_4\(0\)',r['port'])[1])
        q=queue[int(r['bin'])//80,s]
        q['peak']=max(q['peak'],r['peak']);q['area']+=r['area'];q['ecn']+=r['ecn']
    rows=[]
    for p in range(16):
        lo,hi=p*80,(p+1)*80
        fg=[r for r in a['source_route_bins_10us'] if lo<=r['bin']*10<hi]
        packets=sum(r['packets'] for r in fg)
        for s in range(8):
            arrivals=[r for r in a['background_target_arrival_1us'] if r['spine']==s and lo<=r['bin']<hi]
            bg=sum(r['wire_bytes'] for r in arrivals)
            own=sum(r['wire_bytes'] for r in arrivals if r['phase']==p)
            count=sum(r.get('S'+str(s),0) for r in fg)
            q=queue[p,s]
            active=sum(t['first_source_leaf_ps']/1e6<=lo and t['last_source_leaf_ps']/1e6>=hi for f,t in a['background_transit'].items() if int(f)<=16)
            rows.append(dict(phase=p,start_us=lo,end_us=hi,spine=s,planned_hot=s in phase_paths(p),
                all_16_source_packet_envelopes_cover_phase=active==16,foreground_packets=count,
                foreground_share=count/packets if packets else None,
                foreground_source_wire_Gbps=count*4160*8/80000,
                background_arrival_wire_Gbps=bg*8/80000,own_phase_background_wire_Gbps=own*8/80000,
                foreground_physical_service_Gbps=service[p,s][0]*8/80000,
                background_physical_service_Gbps=service[p,s][1]*8/80000,
                physical_unused_capacity_Gbps=400-sum(service[p,s].values())*8/80000,
                queue_peak_wire_bytes=q['peak'],queue_mean_wire_bytes=q['area']/80000000,physical_ecn_marks=q['ecn']))
    events=Counter(e['state']['cause'] for e in a['EV_feedback_and_SKIP'])
    first=min(e['state']['ts_ps'] for e in a['EV_feedback_and_SKIP'] if e['state']['cause']=='ECN')/1e6
    summary={k:a[k] for k in ('foreground_CCT_us','foreground_effective_Gbps','foreground_completed','background_completed','background_mean_FCT_us','background_P99_FCT_us','all_business_finish_us')}
    summary.update(binary_sha256=manifest['binary_sha256'],input_sha256=manifest['input_sha256'],
        EV_events=dict(events),first_ECN_to_SKIP_transition_us=first,
        foreground_qp=a['qp'],metadata=a['metadata'],
        gate='STOP: prewarm is not congested; background tails overlap stages; strong MRC avoidance not established',
        limitations=['Foreground route shares refer to source-leaf decisions, not destination arrival throughput.',
          'Queue peaks/means do not measure sustained time above ECN threshold; wire queue differs from MMU ECN accounting.',
          'H has no GLB monitoring; remote state, Top4 and HG effects are untested.',
          'ACK histograms were not retained; complete ECN-to-EV transition chains are retained.'])
    with (root/'phase_results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    (root/'phase_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    return summary

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args()
    print(json.dumps(analyze(args.root),indent=2))
