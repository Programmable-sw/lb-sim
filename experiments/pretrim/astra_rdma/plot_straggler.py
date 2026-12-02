import argparse,csv,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
parser=argparse.ArgumentParser(description='Plot verified message 4031 trace runs')
parser.add_argument('--out',type=Path,required=True,help='trace directory from run_straggler.py')
ROOT=parser.parse_args().out
data={};summary=[]
for label in ('off','ingress'):
 d=ROOT/label
 m=next(x for x in csv.DictReader((d/'MESSAGES.csv').open()) if x['message']=='4031')
 start=float(m['time_us']);end=float(m['host_complete_us']);ack=float(m['ack_complete_us'])
 windows=[];tx=[]
 for l in (d/'stdout.log').open():
  if '"event":"straggler_' not in l:continue
  x=json.loads(l);x['elapsed_us']=x['time_us']-start
  (windows if x['event']=='straggler_window' else tx).append(x)
 for name,rows in [('WINDOW',windows),('TX',tx)]:
  with (d/(name+'.csv')).open('w') as f:
   w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
 edges=np.arange(0,ack-start+5,5.0)
 rates=np.histogram([x['elapsed_us'] for x in tx],bins=edges,weights=[x['wire_bytes'] for x in tx])[0]*8/5000
 with (d/'RATE_5US.csv').open('w') as f:
  w=csv.writer(f);w.writerow(['elapsed_bin_start_us','absolute_bin_start_us','wire_gbps'])
  w.writerows(zip(edges[:-1],edges[:-1]+start,rates))
 data[f"{label} ({m['src_nic']} → {m['dst_nic']})"]=(start,end,ack,windows,edges,rates)
 summary.append(dict(scheme=label,src=int(m['src_nic']),dst=int(m['dst_nic']),message=4031,start_us=start,host_complete_us=end,ack_complete_us=ack,host_fct_us=end-start))
for relative in (False,True):
 fig,axes=plt.subplots(2,1,figsize=(11,7),sharex=True)
 for label,(start,end,ack,windows,edges,rates) in data.items():
  offset=0 if relative else start
  axes[0].step([x['elapsed_us']+offset for x in windows],[x['cwnd_bytes']/1024 for x in windows],where='post',label=label)
  axes[1].stairs(rates,edges+offset,label=label)
  for ax in axes:ax.axvline(end-start+offset,linestyle=':',alpha=.4)
 axes[0].set_ylabel('cwnd (KiB)');axes[1].set_ylabel('Actual source wire rate (Gbps)')
 axes[1].set_xlabel('Time since QP start (us)' if relative else 'Simulation time (us)')
 for ax in axes:ax.legend();ax.grid(alpha=.25)
 fig.suptitle('Message 4031 | 5 µs rate bins\nDotted lines: unique host completion; ECN and NACK enabled')
 fig.tight_layout();fig.savefig(ROOT/('RELATIVE.png' if relative else 'ABSOLUTE.png'),dpi=180);plt.close(fig)
with (ROOT/'SUMMARY.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=summary[0]);w.writeheader();w.writerows(summary)
(ROOT/'README.md').write_text('# QP trace\n\nNo Trim and ingress, seed41. Source and destination for message 4031 are recorded in SUMMARY.csv. Window sampled after each simulation event when window/inflight changes. Rate is actual source-link wire bytes in 5us bins, not CC target rate. TX CSV includes attempts. Host completion and ACK completion are distinct. All message completion times must exactly match archived runs before plots are generated.\n')
