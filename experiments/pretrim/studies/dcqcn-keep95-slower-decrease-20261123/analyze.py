from pathlib import Path
import json,gzip,collections,csv,sys,fcntl
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
p=(Path(__file__).resolve().parents[2] / 'results/dcqcn-keep95-slower-decrease-20261123')
analysis_lock=(p/'analysis.lock').open('w');fcntl.flock(analysis_lock,fcntl.LOCK_EX)
results={}
for d in sorted(p.glob((sys.argv[1] if len(sys.argv)>1 else '*')+'/run')):
 if not(d/'STATUS.json').exists():continue
 if (d/'METRICS.json').exists():results[d.parent.name]=json.loads((d/'METRICS.json').read_text());continue
 args=json.loads((d/'RUN.json').read_text())['argv'];end=float(args[args.index('--study-end-us')+1]);kmin=float(args[args.index('--leaf-ecn-kmin-kib')+1]);start=100.;cutoff=end-min(25000,(end-100)/2);nb=int((end-start)/100)
 n=len(list(csv.DictReader((d.parent/'TRAFFIC.csv').open())));counts=np.zeros((nb,n));ts=[];ws=[];qts=[0.];qvals=[0];fifo=collections.deque();q=0;native={};pfc=0;complete=0;rto=0;retransmits=0;first={};first_cut=None;reasons=collections.Counter();cutalpha=[];cutfractions=[]
 for line in gzip.open(d/'trace.jsonl.gz','rt'):
  kind=line.split('\"event\":\"',1)[-1].split('\"',1)[0]
  if kind not in {'source_packet_tx','port_enqueue','tx_start','PFC_TX','PFC_RX','flow_complete','budget_status','rate_change','rto','retransmit'}:continue
  e=json.loads(line);kind=e['event']
  if 'time_us' not in e:
   assert kind.endswith(('_config','_summary')),kind
   continue
  t=e['time_us']
  if kind=='rate_change' and e['new_gbps']<e['old_gbps'] and first_cut is None:first_cut=t
  if kind=='source_packet_tx':
   first.setdefault(e['flow'],e['current_rate_gbps']);ix=int((t-start)/100)
   if start<=t<end:counts[ix,int(e['flow'][1:])]+=1
  elif kind=='port_enqueue'and e['priority']=='data':fifo.append(e['memory_bytes']);q+=e['memory_bytes'];qts.append(t);qvals.append(q)
  elif kind=='tx_start'and e['priority']=='data':q-=fifo.popleft();assert q>=0;qts.append(t);qvals.append(q);ts.append(t);ws.append(e['wire_bytes'])
  elif kind in ('PFC_TX','PFC_RX'):pfc+=1
  elif kind=='rto':rto+=1
  elif kind=='retransmit':retransmits+=1
  elif kind=='flow_complete':complete+=1
  elif kind=='budget_status':native=e
  elif kind=='rate_change'and t>=cutoff:
   reasons[e['reason']]+=1
   if e['new_gbps']<e['old_gbps']:
    cutalpha.append(e['alpha']);cutfractions.append(1-e['new_gbps']/e['old_gbps'])
 assert not complete and len(first)==n and set(first.values())=={20.}
 for name in ('mmu_budget_violations','headroom_violations','serializer_overlap_violations','paused_tx_start_violations','admission_drops'):assert native[name]==0
 t=np.array(ts);w=np.array(ws);ends=t+w/50000;prefix=np.r_[0,np.cumsum(w)];bounds=np.arange(start,end+1,100);idx=np.searchsorted(t,bounds,side='left');last=np.maximum(0,idx-1);cum=prefix[idx]-np.where(idx>0,np.maximum(0,ends[last]-bounds)*50000,0);out=np.diff(cum)*8/100000;assert out.max()<400.00001
 grid=np.arange(start,end,1);v=np.array(qvals)[np.searchsorted(qts,grid,side='right')-1]/1024;tx=counts*4150*8/100000;tailq=v[grid>=cutoff];rates=tx[int((cutoff-start)/100):].mean(axis=0);mid=(bounds[:-1]+bounds[1:])/2
 r=dict(n_qp=n,qmean=float(tailq.mean()),qstd=float(tailq.std()),qmin=float(tailq.min()),qmax=float(tailq.max()),qzero=float(np.mean(tailq==0)),out=float(out[int((cutoff-start)/100):].mean()),out_std=float(out[int((cutoff-start)/100):].std()),rates=rates.tolist(),jain=float(rates.sum()**2/(n*(rates*rates).sum())),pfc=pfc,rto_events=rto,retransmit_events=retransmits,reasons=reasons,mean_cut_alpha=float(np.mean(cutalpha))if cutalpha else 0,physical_pass=True,all_initial20=True,end_us=end)
 r['actual_cut_mean_percent']=float(np.mean(cutfractions)*100) if cutfractions else 0
 r['actual_cut_max_percent']=float(max(cutfractions)*100) if cutfractions else 0
 r['cuts_at_5pct_cap_fraction']=float(np.mean(np.array(cutfractions)>=.05-1e-6)) if cutfractions else 0
 r['first_rate_cut_elapsed_us']=None if first_cut is None else first_cut-start
 above=np.flatnonzero(v>kmin)
 r['first_queue_above_kmin_elapsed_us']=float(grid[above[0]]-start) if len(above) else None
 r['all_sources_active_tail']=bool(np.all(counts[-10:].sum(axis=0)>0))
 tail_ms=tx[-50:].reshape(5,10,n).mean(axis=1)
 r['fair_last5ms']=bool(np.all((tail_ms>=.95*400/n)&(tail_ms<=1.05*400/n)))
 r['last5ms_qp_gbps']=tail_ms.tolist()
 r['queue_pass']=r['qstd']<=15 and r['out']>=396
 r['per5ms']=[dict(start_ms=lo/1000,qmean=float(v[(grid>=start+lo)&(grid<start+lo+5000)].mean()),qstd=float(v[(grid>=start+lo)&(grid<start+lo+5000)].std()))for lo in range(0,int(end-start),5000)]
 (d/'METRICS.json').write_text(json.dumps(r,indent=2));results[d.parent.name]=r
 np.savez_compressed(d/'CURVES.npz',elapsed_ms=(grid-start)/1000,queue=v,mid_ms=(mid-start)/1000,tx=tx,egress=out)
 fig,axes=plt.subplots(3,1,figsize=(12,9),sharex=True);axes[0].plot((mid-start)/1000,tx.sum(axis=1),label='Sum source TX',lw=.7);axes[0].plot((mid-start)/1000,out,label='Incast egress',lw=.7);axes[0].axhline(400,color='black',ls='--');axes[0].legend();axes[0].set_ylabel('Gbps')
 axes[1].plot((grid-start)/1000,v,lw=.6);axes[1].axhline(kmin,color='black',ls='--');axes[1].set_ylabel('Queue KiB')
 for i in range(n):axes[2].plot((mid-start)/1000,tx[:,i],color=f'C{i%10}',lw=.5,alpha=.6)
 axes[2].axhline(400/n,color='black',ls='--');axes[2].set_ylabel('Per-QP Gb/s');axes[2].set_xlabel('Elapsed ms')
 for ax in axes:ax.grid(alpha=.2)
 fig.suptitle(d.parent.name);fig.tight_layout();fig.savefig(d/'CURVES.png',dpi=130);plt.close(fig)
 print(d.parent.name,json.dumps({k:v for k,v in r.items()if k not in ('rates','per5ms','last5ms_qp_gbps')}),flush=True)
if len(sys.argv)==1:(p/'SUMMARY.json').write_text(json.dumps(results,indent=2))
