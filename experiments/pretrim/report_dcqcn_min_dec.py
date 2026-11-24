"""Predeclared statistical-settling metrics; never classify final drain as convergence."""
import argparse,collections,csv,gzip,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

METRICS=('mean','std','p95')
def settling(windows):
 ref={k:float(np.mean([w[k]for w in windows[-4:]]))for k in METRICS}
 tol={k:max(ref[k]*(.1 if k=='mean'else .2),5 if k=='mean'else 10)for k in METRICS}
 for w in windows:w['passes']=all(abs(w[k]-ref[k])<=tol[k]for k in METRICS)
 candidates=[i for i in range(len(windows)-2)if all(w['passes']for w in windows[i:])]
 return dict(reference=ref,tolerance=tol,settle_time_us=windows[candidates[0]]['start_us']if candidates else None)

def load(path):
 argv=json.loads((path/'RUN.json').read_text())['argv'];initial=float(argv[argv.index('--dcqcn-initial-rate-gbps')+1])if '--dcqcn-initial-rate-gbps'in argv else 400.
 q=0;fifo=collections.deque();qs=[(0.,0)];tx=[];source=[];rates={f'f{i}':[(100.,initial)]for i in range(4)};done={};native={};marks=0
 for line in gzip.open(path/'trace.jsonl.gz','rt'):
  e=json.loads(line);k=e['event'];t=e['time_us']
  if k=='port_enqueue'and e['priority']=='data':fifo.append(e['memory_bytes']);q+=e['memory_bytes'];qs.append((t,q))
  if k=='tx_start'and e['priority']=='data':q-=fifo.popleft();assert q>=0;qs.append((t,q));tx.append((t,e['wire_bytes']))
  if k=='rate_change':rates[e['flow']].append((t,e['new_gbps']))
  if k=='source_packet_tx':source.append((t,e['flow']))
  if k=='flow_complete':done[e['flow']]=t
  if k=='ecn_decision':marks+=e['marked']
  if k in ('config','resolved_config','budget_status','summary','dcqcn_model_summary','dcqcn_nvidia_summary','receiver_audit_summary'):native.setdefault(k,[]).append(e)
 assert q==0 and not fifo and len(done)==4
 b=native['budget_status'][0];assert b['run_valid']and b['final_drained']
 return dict(qs=np.array(qs),tx=np.array(tx),source=source,rates=rates,done=done,native=native,marks=marks)

def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--baseline',type=Path);p.add_argument('--cases',nargs='+',help='LABEL=run-directory');a=p.parse_args()
 raw={}if a.cases else ({f'{m}_{us}us':load(root/m)for root,us in [(a.baseline,50),(a.root,20)]for m in ('keep95','keep80')}if a.baseline else {m:load(a.root/m)for m in ('keep95','keep80')})
 if a.cases:raw={label:load(Path(path))for label,path in (item.split('=',1)for item in a.cases)}
 active_end=min(min(r['done'].values())for r in raw.values())-10
 full_end=100+int((active_end-100)//500)*500;assert full_end>=2100
 grid=np.arange(100,full_end,1.);late=full_end-2000;results={};prepared={}
 for model,r in raw.items():
  qs=r['qs'];ts=qs[:,0];values=qs[:,1]/1024
  samples=values[np.searchsorted(ts,grid,side='right')-1]
  windows=[]
  for start in np.arange(100,full_end,500):
   v=samples[(grid>=start)&(grid<start+500)]
   windows.append(dict(start_us=float(start),mean=float(v.mean()),std=float(v.std()),p95=float(np.percentile(v,95))))
  convergence=settling(windows)
  mask=grid>=late;v=samples[mask];left=np.maximum(ts[:-1],late);right=np.minimum(ts[1:],full_end);weights=np.maximum(0,right-left)
  tx=r['tx'];bits=tx[(tx[:,0]>=late)&(tx[:,0]<full_end),1].sum()*8
  rate_samples={}
  for name,rr in r['rates'].items():
   rr=np.array(rr);rate_samples[name]=rr[np.maximum(0,np.searchsorted(rr[:,0],grid,side='right')-1),1]
  actual={f:sum(late<=t<full_end and name==f for t,name in r['source'])*4150*8/2000000 for f in rate_samples}
  av=np.array(list(actual.values()));jain=float(av.sum()**2/(4*(av**2).sum()))
  s=dict(common_all_active_end_us=active_end,full_window_end_us=full_end,late_interval_us=[late,full_end],convergence=convergence,windows=windows,
   queue_mean_kib=float((values[:-1]*weights).sum()/2000),queue_std_kib=float(v.std()),queue_p5_kib=float(np.percentile(v,5)),queue_p95_kib=float(np.percentile(v,95)),queue_min_kib=float(v.min()),queue_max_kib=float(v.max()),queue_peak_to_peak_kib=float(np.ptp(v)),queue_peak_all_kib=float(values.max()),queue_peak_time_us=float(ts[np.argmax(values)]),last_above_kmax_sample_us=float(grid[samples>1600][-1])if np.any(samples>1600)else None,
   bottleneck_wire_gbps=float(bits/2000000),source_wire_gbps=actual,source_jain=jain,mean_fct_us=float(np.mean(list(r['done'].values()))-100),max_fct_us=max(r['done'].values())-100,fct_us={f:t-100 for f,t in r['done'].items()},ecn_marks=r['marks'],native=r['native'])
  above=np.flatnonzero((ts<full_end)&(values>1600))
  s['large_queue_clear_elapsed_us']=(float(ts[above[-1]+1]-100)if ts[above[-1]+1]<=full_end and values[above[-1]+1]<=1600 else None)if len(above)else 0.0
  s['robust_amplitude_kib']=s['queue_p95_kib']-s['queue_p5_kib'];s['settling_elapsed_us']=convergence['settle_time_us']-100 if convergence['settle_time_us']is not None else None
  results[model]=s;prepared[model]=(samples,rate_samples)
  with (a.root/(model+'_QUEUE.csv')).open('w')as f:
   w=csv.writer(f);w.writerow(['time_us','q_kib',*rate_samples]);w.writerows(zip(grid,samples,*rate_samples.values()))
  with (a.root/(model+'_WINDOWS.csv')).open('w')as f:
   w=csv.DictWriter(f,fieldnames=list(windows[0]));w.writeheader();w.writerows(windows)
 # Preserve context: full flow lifetime, common late interval, and window diagnostics.
 fig,axes=plt.subplots(3,1,figsize=(11,10),sharex=True)
 for model,r in raw.items():
  label='retain '+model[4:].replace('_','% / ')+(''if '_'in model else '%');qs=r['qs'];axes[0].plot(qs[:,0],qs[:,1]/1024,label=label,lw=1)
  bins=np.arange(100,max(r['done'].values())+21,20);h,_=np.histogram(r['tx'][:,0],bins,weights=r['tx'][:,1]);axes[1].plot((bins[1:]+bins[:-1])/2,h*8/20000,label=label)
  axes[2].plot(grid,sum(prepared[model][1].values()),label=label)
 for ax in axes:ax.axvspan(late,full_end,color='green',alpha=.08);ax.grid(alpha=.25);ax.legend()
 axes[0].axhline(100,color='gray',ls='--');axes[0].axhline(1600,color='gray',ls=':')
 axes[0].set_ylabel('Queue (KiB)');axes[1].set_ylabel('Egress wire rate (Gbps)');axes[2].set_ylabel('Sum of QP rate limits (Gbps)');axes[2].set_xlabel('Simulation time (us)')
 fig.suptitle('4-to-1: retain 80% vs 95% | g=1/256 | CNP/decrease=2us')
 fig.tight_layout();fig.savefig(a.root/'FULL.png',dpi=150);fig.savefig(a.root/'FULL.pdf')
 axes[-1].set_xlim(late,full_end);axes[0].set_ylim(0,max(s['queue_max_kib']for s in results.values())*1.15);fig.savefig(a.root/'LATE_QUEUE.png',dpi=150)
 axes[-1].set_xlim(100,1100);axes[0].set_ylim(0,max(s['queue_peak_all_kib']for s in results.values())*1.05);fig.savefig(a.root/'STARTUP.png',dpi=150)
 fig2,axs=plt.subplots(3,1,figsize=(10,8),sharex=True)
 for model,s in results.items():
  for ax,k in zip(axs,METRICS):
   ax.plot([w['start_us']+250 for w in s['windows']],[w[k]for w in s['windows']],marker='o',label=model);ax.set_ylabel(k+' q (KiB)');ax.grid(alpha=.2);ax.legend()
 axs[-1].set_xlabel('500us window midpoint (us)');fig2.tight_layout();fig2.savefig(a.root/'WINDOW_STABILITY.png',dpi=150)
 (a.root/'COMPARISON.json').write_text(json.dumps(results,indent=2)+'\n')
 print(json.dumps({m:{k:v for k,v in r.items()if k not in ('native','windows')}for m,r in results.items()},indent=2))
if __name__=='__main__':main()
