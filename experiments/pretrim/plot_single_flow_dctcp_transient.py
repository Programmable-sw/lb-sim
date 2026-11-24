"""Plot archived DCTCP_variant measurements; no simulation or model changes."""
from pathlib import Path
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BASE=Path(__file__).resolve().parent/'results'
OUT=BASE/'single-flow-os1-model-20261122'
st=pd.read_csv(OUT/'STATE_025US.csv')
rt=pd.read_csv(OUT/'RATE_1US.csv')
pauses=pd.read_csv(OUT/'NIC_PAUSE_INTERVALS.csv')
dc=pd.read_csv(BASE/'single-flow-dcqcn-model-20261122/STATE_025US.csv')
result=json.loads((OUT/'MODEL_RESULT.json').read_text())
assert (st.pg_bytes==st.egress_bytes).all()
plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
fig,axs=plt.subplots(3,1,figsize=(12,9),sharex=True,constrained_layout=True)
for k,label in [('arrival_wire','A：到达ToR'),('egress_wire','B：ToR→NIC'),('consume_memory','C：Host实际消费')]:
    axs[0].plot(rt.end_us,rt[k+'_gbps'].rolling(5).mean(),label=label+'（5μs均值）',lw=1)
axs[0].set_ylabel('速率 Gbps');axs[0].set_ylim(0,450)
window=axs[0].twinx()
window.plot(st.time_us,st.cwnd_bytes/1024,'--',color='black',lw=1,label='cwnd（右轴）')
window.plot(st.time_us,st.outstanding_accounted_bytes/1024,':',color='purple',lw=1,label='未确认量（右轴，wire计账）')
window.set_ylabel('窗口 / 未确认量 KiB');window.set_ylim(0,550)
window.legend(loc='upper right',fontsize=8)
axs[1].plot(st.time_us,st.egress_bytes/1024,label='DCTCP_variant ToR TX')
axs[1].plot(dc.time_us,dc.egress_bytes/1024,'--',label='DCQCN ToR TX（对照）',alpha=.65)
axs[1].plot(st.time_us,st.rx_bytes/1024,label='DCTCP_variant NIC RX',alpha=.8)
axs[1].set_ylabel('缓存 KiB');axs[1].set_ylim(-40,1120)
axs[2].plot(st.time_us,st.pg_bytes/1024,label='DCTCP_variant Ingress PG')
axs[2].plot(st.time_us,st.xoff_bytes/1024,label='动态XOFF',color='red')
axs[2].set_ylabel('PG / XOFF KiB');axs[2].set_xlabel('仿真时间 μs');axs[2].set_ylim(-40,1180)
for i,ax in enumerate(axs):
    ax.axvline(129,color='black',ls=':',label='NIC降为200G')
    for a,b in pauses.itertuples(index=False,name=None):
        if a<529 and b>100:ax.axvspan(a,b,color='orange',alpha=.12)
    ax.set_xlim(100,529);ax.grid(alpha=.2)
    ax.legend(fontsize=8,ncol=2,loc='upper left' if i==0 else 'best')
fig.suptitle('窗口型DCTCP_variant：NIC消费400→200G后的局部过程\nOS1 / 64NIC / α=1/16；阴影=本组实际末跳PFC暂停；无Trimming')
fig.savefig(OUT/'04_DCTCP_TRANSIENT_COMPARISON.png',dpi=160)
plt.close(fig)
print('Saved',OUT/'04_DCTCP_TRANSIENT_COMPARISON.png')
print('First window block:',result['first_window_block']['time_us'])
print('First CE ACK:',result['first_ce_ack']['time_us'])
