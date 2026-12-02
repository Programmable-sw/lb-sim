"""Read-only replay of archived receive-post/host-delivery causal dependencies."""
import csv,json
from pathlib import Path
from analyze_groups_pfc import write_csv
from run_project_direct8_compare import OUT as BASE
OUT=BASE/'receive-chain-audit'

def audit(policy):
 d=BASE/f'g1-astra-{policy}'
 rows=list(csv.DictReader((d/'MESSAGES.csv').open()))
 outgoing={int(x['dst_nic']):x for x in rows if x['src_nic']=='56'}
 incoming={int(x['src_nic']):x for x in rows if x['dst_nic']=='56'}
 stats={}
 for line in (d/'stdout.log').open():
  if not line.startswith('{'):continue
  x=json.loads(line)
  if x.get('event')=='light_qp_reliable_summary':stats[x['flow']]=x
 gates=[];waiters=[]
 for k in range(1,64):
  src=(56-k)%64;post=float(outgoing[(56+k)%64]['time_us']);r=incoming[src]
  host=float(r['host_complete_us']);matched=max(post,host)
  gates.append((matched,src,post,host))
  waiters.append(dict(policy=policy,ordinal=k,source=src,post_receive_us=post,host_complete_us=host,
   matched_receive_us=matched,delivered_before_post_us=max(0,post-host)))
 gates.sort();edges=[]
 for ordinal,(matched,src,post,host) in enumerate(gates[:55],9):
  dst=(56+ordinal)%64;r=outgoing[dst];actual=float(r['time_us'])
  assert abs(actual-matched-.01)<1e-6,(policy,ordinal,actual,matched)
  edges.append(dict(policy=policy,send_ordinal=ordinal,send_dst=dst,unlock_receive_src=src,
   receive_post_us=post,receive_host_us=host,receive_match_us=matched,
   predicted_send_us=matched+.01,actual_send_us=actual,residual_us=actual-matched-.01))
 slow=[]
 for src in range(40,48):
  r=incoming[src];s=stats['astra-'+r['message']]
  slow.append(dict(policy=policy,source=src,destination=56,start_us=float(r['time_us']),
   host_complete_us=float(r['host_complete_us']),fct_us=float(r['host_complete_us'])-float(r['time_us']),
   trim=s.get('trim',0),unique_trim_psns=s.get('trim_unique_psns',0),repeat_trim=s.get('repeated_trim_packets',0),
   retransmit_packets=s.get('physical_source_retransmit_packets',0),nacks=s.get('nack_arrive',0)))
 timeline=[]
 for t in (439.63,1050,1060,1246,1500,1700,1710,1800,1850,1900):
  received=sum(float(x['host_complete_us'])<=t for x in incoming.values())
  matched=sum(x[0]<=t for x in gates)
  sent=sum(float(x['time_us'])<=t for x in outgoing.values())
  acked=sum(float(x['ack_complete_us'])<=t for x in outgoing.values())
  timeline.append(dict(policy=policy,time_us=t,host_received=received,matched_receives=matched,
   submitted=sent,acked=acked,active_unacked=sent-acked))
 return waiters,edges,slow,timeline

if __name__=='__main__':
 OUT.mkdir(exist_ok=True)
 results=[audit(p) for p in ('off','ingress')]
 for i,name in enumerate(('RECEIVE_POST_MATCH','UNLOCK_SEND_EDGES','EIGHT_WAITING_QPS','NIC56_TIMELINE')):
  write_csv(OUT/(name+'.csv'),sum([x[i] for x in results],[]))
 print('Verified all 55 receive-driven sends in both runs; residual < 1 picosecond.')
