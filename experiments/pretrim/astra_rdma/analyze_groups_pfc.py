"""Event evidence, not aggregate-difference-only PFC attribution."""
import csv
import json
from pathlib import Path
import sys

def write_csv(path,rows):
    if not rows:return
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(rows)

def analyze(d):
    result=json.loads((d/'RESULT.json').read_text())
    events=[];samples=[];residents=[];active={};intervals=[];xoffs=[];hops=[]
    messages={int(r['message']):r for r in csv.DictReader((d/'MESSAGES.csv').open())}
    for line in (d/'stdout.log').open():
        if not line.startswith('{'):continue
        e=json.loads(line)
        if e.get('event')=='light_qp_link_summary':hops.append(e)
        if e.get('event')=='astra_queue_sample':samples.append(e)
        if e.get('event')=='astra_xoff_residents':residents.append(e)
        if e.get('event')!='astra_causal':continue
        events.append(e);kind=e['kind'];t=e['time_us']
        if kind in ('PFC_RX','NIC_PFC_RX','upstream_pfc_expire','leaf_pfc_expire'):
            port=e.get('paused_port',e.get('port'))
            on=kind in ('PFC_RX','NIC_PFC_RX') and e['xoff']
            if on and port not in active:active[port]=t
            elif not on and port in active:
                begin=active.pop(port)
                intervals.append(dict(port=port,start_us=begin,end_us=t,duration_us=t-begin))
        if kind=='switch_mmu_xoff':
            xoffs.append(dict(e,target_egress_paused=('leaf7-nic56' in active),
                              target_pause_start_us=active.get('leaf7-nic56','')))
    assert not active,active
    fabric=[v for v in intervals if '-spine' in v['port'] or ('spine' in v['port'] and '-leaf' in v['port'])]
    total=sum(v['duration_us'] for v in fabric)
    assert abs(total-result['fabric_pause_link_us'])<0.001,(total,result['fabric_pause_link_us'])
    target=[v for v in intervals if v['port']=='leaf7-nic56']
    leaf=[e for e in xoffs if e['switch']=='leaf7' and e['ingress']>=8]
    for e in leaf:
        same=next((r for r in residents if r['time_us']==e['time_us'] and r['ingress']==e['ingress']),None)
        e['target_resident_bytes']=same['egresses'].get('leaf7-nic56',0) if same else ''
        e['resident_egresses']=json.dumps(same['egresses']) if same else ''
    write_csv(d/'PFC_EVENTS.csv',events);write_csv(d/'PAUSE_INTERVALS.csv',intervals)
    write_csv(d/'LEAF7_XOFF_CAUSAL.csv',leaf)
    write_csv(d/'QUEUE_SAMPLES.csv',[{**{k:v for k,v in e.items() if k!='pgs'},'pgs':json.dumps(e['pgs'])} for e in samples])
    healthy_hops=[h for h in hops if int(messages[int(h['flow'].split('-')[1])]['dst_nic'])!=56
                  and 'spine' in h['link'] and h['packet_pause_wait_sum_us']>0]
    write_csv(d/'HEALTHY_FABRIC_WAIT.csv',healthy_hops)
    row=dict(case=d.name,**result,target_nic_pause_us=sum(v['duration_us'] for v in target),
             target_nic_pause_episodes=len(target),first_target_pause_us=target[0]['start_us'] if target else '',
             leaf7_uplink_xoffs=len(leaf),leaf7_uplink_xoffs_while_target_paused=sum(e['target_egress_paused'] for e in leaf),
             first_leaf7_uplink_xoff_us=leaf[0]['time_us'] if leaf else '',
             healthy_messages_with_fabric_wait=len({h['flow'] for h in healthy_hops}),
             healthy_packet_fabric_wait_sum_us=sum(h['packet_pause_wait_sum_us'] for h in healthy_hops),
             sampled_target_egress_peak_bytes=max(e['egress_bytes'] for e in samples),
             min_sampled_pg_margin_bytes=min(e['xoff_bytes']-p['bytes'] for e in samples for p in e['pgs']))
    row['spine_to_leaf7_pause_link_us']=sum(v['duration_us'] for v in intervals if v['port'].startswith('spine') and v['port'].endswith('-leaf7'))
    row['leaf7_uplink_xoffs_during_degradation']=sum(50<=e['time_us']<1050 for e in leaf)
    row['leaf7_uplink_xoffs_after_restoration']=sum(e['time_us']>=1050 for e in leaf)
    for label,targeted in [('target',True),('healthy',False)]:
        fcts=[float(r['host_complete_us'])-float(r['time_us']) for r in messages.values() if (int(r['dst_nic'])==56)==targeted]
        row[label+'_message_mean_host_fct_us']=sum(fcts)/len(fcts)
    (d/'CAUSAL_RESULT.json').write_text(json.dumps(row,indent=2)+'\n')
    return row

if __name__=='__main__':
    out=Path(sys.argv[1]);rows=[analyze(out/c) for c in ('grouped','normal','consume200','consume100') if (out/c/'RESULT.json').exists()]
    write_csv(out/'RESULTS.csv',rows)
    print(json.dumps(rows,indent=2))
