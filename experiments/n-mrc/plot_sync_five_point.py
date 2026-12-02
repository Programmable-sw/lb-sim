"""Five measured configurations, reusing the existing Chinese PPT style."""
import argparse,hashlib,json,warnings
from pathlib import Path
import numpy as np
from plot_sync_visuals import setup,figure,clean,save,rows,plt
from compare_sync_five_point import LABELS

COLORS=['#285A86','#ACD8C7','#6CB7AF','#378D9D','#18516F']
NAMES=['MRC-only','15µs','30µs','50µs','100µs']

def draw(root):
    setup();g={r['label']:r for r in rows(root,'global_metrics')};x=np.array([15,30,50,100]);xt=['15','30','50','100']
    end=json.loads((root/'manifest.json').read_text())['common_window_us'][1]
    config='128 NIC｜8 Spine / 8 Leaf｜400G｜20MiB｜P8、4轮原始A2A＋3200背景QP｜seed13'
    scope=f'路径共同窗口0–{end/1000:g}ms；CC为65024前景QP完整生命周期；单seed；间隔与lease成组变化。'
    def bar(ax,key,title,unit,scale=1,fmt='.2f',percent=False):
        vals=[g[l][key]/scale for l in LABELS];ax.bar(np.arange(5),vals,color=COLORS,width=.62)
        ax.set_xticks(np.arange(5));ax.set_xticklabels(NAMES);clean(ax,title,unit);ax.set_ylim(0,max(vals)*1.30)
        for i,v in enumerate(vals):
            text=format(v,fmt)+(f"\n{g[LABELS[i]]['CCT_vs_H_pct']:+.2f}%" if percent else '')
            ax.text(i,v+max(vals)*.025,text,ha='center',fontsize=13,weight='bold')
    def line(ax,key,title,unit,scale=1,fmt='.2f'):
        vals=[g[l][key]/scale for l in LABELS[1:]];base=g['H'][key]/scale
        ax.plot(x,vals,color=COLORS[-1],lw=2,zorder=2)
        ax.scatter(x,vals,c=COLORS[1:],s=75,zorder=3);ax.axhline(base,color=COLORS[0],ls='--',label=f'MRC-only = {base:{fmt}}')
        for i,v in enumerate(vals):ax.annotate(format(v,fmt),(x[i],v),xytext=(0,9),textcoords='offset points',ha='center',fontsize=12)
        ax.set_xticks(x);ax.set_xticklabels(xt);ax.set_xlabel('GCN最短间隔（µs）',fontsize=12);clean(ax,title,unit)
        ymax=max(max(vals),base);ax.set_ylim(0,ymax*1.25 if ymax else 1);ax.legend(frameon=False,fontsize=11,loc='upper left')
    f=figure('五组A2A总CCT：不预设反馈配置与性能单调',config,scope)
    ax=f.add_axes([.10,.17,.84,.63]);bar(ax,'CCT_ms','四轮总完成时间及相对MRC-only变化','CCT（ms）',fmt='.3f',percent=True);save(root,f,'A2A_CCT_5point')
    f=figure('路径负载不均衡与GCN反馈配置',config,scope+' CV为活跃Leaf-bin等权。')
    gs=f.add_gridspec(1,2,left=.09,right=.95,bottom=.19,top=.79,wspace=.28)
    line(f.add_subplot(gs[0,0]),'common_CV_mean','路径数据利用率CV均值','CV（无量纲）',fmt='.3f')
    line(f.add_subplot(gs[0,1]),'common_CV_P99','路径数据利用率CV P99','CV（无量纲）',fmt='.3f');save(root,f,'Path_CV_5point')
    f=figure('真实出口：利用率、平均队列与分箱长尾',config,scope+' P95不是瞬时P95。')
    gs=f.add_gridspec(1,3,left=.08,right=.96,bottom=.20,top=.79,wspace=.35)
    line(f.add_subplot(gs[0,0]),'common_data_util','数据利用率','利用率（%）',scale=.01,fmt='.1f')
    line(f.add_subplot(gs[0,1]),'common_queue_mean_KiB','平均egress队列','队列（KiB）',fmt='.1f')
    line(f.add_subplot(gs[0,2]),'common_queue_bin_mean_P95_KiB','分箱队列P95','队列（KiB）',fmt='.1f');save(root,f,'Path_congestion_5point')
    f=figure('NSCC动作：普通MD与QA分别统计',config,scope+' 动作次数不等于实际发送限制。')
    gs=f.add_gridspec(1,2,left=.09,right=.95,bottom=.19,top=.79,wspace=.28)
    line(f.add_subplot(gs[0,0]),'MD','普通乘性减窗','次数（千）',scale=1000,fmt='.1f')
    line(f.add_subplot(gs[0,1]),'QA','QuickAdapt','次数（千）',scale=1000,fmt='.1f');save(root,f,'NSCC_actions_5point')
    f=figure('真正的cwnd限制：人群、累计等待与长尾',config,scope+' QP·s不是CCT。')
    gs=f.add_gridspec(1,3,left=.08,right=.96,bottom=.20,top=.79,wspace=.35)
    line(f.add_subplot(gs[0,0]),'N4','受限QP数','QP（千个）',scale=1000,fmt='.2f')
    line(f.add_subplot(gs[0,1]),'independent_cwnd_us','独立cwnd等待','累计等待（QP·s）',scale=1e6,fmt='.3f')
    line(f.add_subplot(gs[0,2]),'wait_P99_us','单QP等待P99','等待（µs）',fmt='.1f');save(root,f,'NSCC_wait_5point')
    f=figure('四轮A2A独立CCT：五组同一原始业务',config,'每轮按实际barrier定义；四轮相加为总CCT；不同方案barrier关键lane可能不同。')
    ax=f.add_axes([.10,.17,.84,.63]);rounds=rows(root,'round_CCT');xx=np.arange(4);maxv=0
    for i,l in enumerate(LABELS):
        vals=[r['CCT_ms'] for r in rounds if r['label']==l];pos=xx+(i-2)*.16;maxv=max(maxv,max(vals))
        ax.bar(pos,vals,.15,color=COLORS[i],label=NAMES[i])
        for xp,v in zip(pos,vals):ax.text(xp,v+.045,f'{v:.2f}',ha='center',fontsize=10)
    ax.set_xticks(xx);ax.set_xticklabels(['第1轮','第2轮','第3轮','第4轮']);ax.set_ylim(0,maxv*1.23);clean(ax,'每轮实际耗时','CCT（ms）');ax.legend(frameon=False,ncol=5,fontsize=12,loc='upper left');save(root,f,'A2A_round_CCT_5point')
    f=figure('GCN配置敏感性：性能、物理路径与真实CC等待',config,
        '同输入/同二进制/seed13；仅新增30/45、50/70两组。间隔与lease共同变化，不能分离二者因果贡献。')
    gs=f.add_gridspec(2,2,left=.08,right=.96,bottom=.20,top=.79,hspace=.55,wspace=.24)
    for ax,key,title,unit,scale,fmt in [(f.add_subplot(gs[0,0]),'CCT_ms','总CCT','ms',1,'.3f'),
        (f.add_subplot(gs[0,1]),'common_CV_mean','实际路径利用率CV','CV',1,'.3f'),
        (f.add_subplot(gs[1,0]),'QA','QA次数','千次',1000,'.1f'),
        (f.add_subplot(gs[1,1]),'independent_cwnd_us','累计独立cwnd等待','QP·s',1e6,'.3f')]:bar(ax,key,title,unit,scale,fmt)
    vals=[g[l]['CCT_ms'] for l in LABELS[1:]];mono=all(b>=a for a,b in zip(vals,vals[1:]))
    f.text(.08,.115,'本seed四档GLB配置CCT'+('单调上升。' if mono else '并非单调上升，保留真实波动。'),fontsize=15,weight='bold')
    f.text(.08,.075,'并列指标支持机制分析，但不把状态年龄、QA与CCT相关性自动解释为完整因果链。',fontsize=14)
    save(root,f,'PPT_summary_5point_1920x1080')
    m=json.loads((root/'manifest.json').read_text());m['figures_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.suffix in ('.png','.pdf','.svg')};m['plotter_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();m['PNG_size']=[1920,1080]
    (root/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n');print('Rendered seven five-point PNG/SVG/PDF figures')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args()
    with warnings.catch_warnings(record=True) as ws:
        warnings.simplefilter('always');draw(a.root)
        missing=[str(w.message) for w in ws if 'Glyph' in str(w.message) and 'missing' in str(w.message)]
        if missing:raise RuntimeError('Missing font glyphs: '+str(missing[:5]))
