"""Deterministic Chinese PPT figures from extracted CSV; no synthetic curves."""
import argparse,csv,hashlib,json,warnings
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager

LABELS=('H','HG15','HG100');NAMES=['MRC-only','MRC+GLB15','MRC+GLB100']
COLORS=['#285A86','#269687','#C64C4C'];INK='#25354A';MUTED='#5A6A7D'

def rows(root,name):
    ans=[]
    for r in csv.DictReader((root/'data'/(name+'.csv')).open()):
        for k,v in r.items():
            if not v:r[k]=None;continue
            try:r[k]=float(v)
            except ValueError:pass
        ans.append(r)
    return ans

def setup():
    font=Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
    font_manager.fontManager.addfont(str(font));family=font_manager.FontProperties(fname=str(font)).get_name()
    plt.rcParams.update({'font.family':family,'font.size':14,'axes.unicode_minus':False,
        'axes.spines.top':False,'axes.spines.right':False,'axes.labelcolor':INK,'text.color':INK,
        'xtick.color':MUTED,'ytick.color':MUTED,'axes.edgecolor':'#BAC3CE',
        'pdf.fonttype':42,'svg.fonttype':'path','savefig.facecolor':'white'})

def figure(title,subtitle,footnote):
    f=plt.figure(figsize=(16,9),dpi=120,facecolor='white')
    f.text(.055,.947,title,fontsize=25,weight='bold',ha='left')
    f.text(.055,.896,subtitle,fontsize=13,color=MUTED)
    f.text(.055,.035,footnote,fontsize=11,color=MUTED)
    return f

def clean(ax,title,ylabel=None):
    ax.set_title(title,loc='left',fontsize=16,pad=13,weight='bold')
    if ylabel:ax.set_ylabel(ylabel,fontsize=13)
    ax.grid(axis='y',color='#E4E9EF',linewidth=.8);ax.set_axisbelow(True);ax.tick_params(labelsize=12)

def bars(ax,values,title,ylabel,fmt='.1f',names=NAMES,pad=1.24):
    x=np.arange(len(values));ax.bar(x,values,color=COLORS[:len(values)],width=.58,zorder=3)
    ax.set_xticks(x);ax.set_xticklabels(names,fontsize=11)
    clean(ax,title,ylabel);ax.set_ylim(0,max(values)*pad if max(values)>0 else 1)
    for i,v in enumerate(values):ax.text(i,v+max(values)*.025,format(v,fmt),ha='center',fontsize=14,weight='bold')

def save(root,f,name):
    for ext in ('png','svg','pdf'):f.savefig(root/(name+'.'+ext),dpi=120)
    plt.close(f)

def draw(root):
    setup();cct={r['label']:r for r in rows(root,'cct')};cc={r['label']:r for r in rows(root,'cc_metrics')}
    scope={r['label']:r for r in rows(root,'scope_metrics') if r['scope']=='common'}
    ages={r['label']:r for r in rows(root,'age_summary') if r['scope']=='common'}
    config='128 NIC｜8 Spine / 8 Leaf｜400G｜20MiB｜P8、4轮A2A＋固定incast｜同一MRC/NSCC｜seed13'
    f=figure('四轮 A2A：100µs 远端反馈下性能明显下降',config,'单seed结果；无重传、RTO、接收窗口越界或共享缓存丢包。柱图从0开始。')
    ax=f.add_axes([.12,.19,.78,.61]);bars(ax,[cct[l]['CCT_ms'] for l in LABELS],'四轮总完成时间','CCT（ms）','.3f',pad=1.28)
    for i,l in enumerate(LABELS[1:],1):ax.text(i,cct[l]['CCT_ms']+1.45,f"相对基线 +{cct[l]['change_pct']:.2f}%",ha='center',color=COLORS[i],weight='bold',fontsize=17)
    save(root,f,'A2A_CCT_comparison')
    f=figure('A2A 分轮对比：GLB100 的额外时间贯穿四轮',config,'每轮按实际barrier定义；同一原始输入、目的顺序、P8调度与固定背景提交序列。')
    ax=f.add_axes([.10,.17,.84,.64]);rounds=rows(root,'round_cct');x=np.arange(4)
    for i,l in enumerate(LABELS):
        vs=[r['CCT_ms'] for r in rounds if r['label']==l];xx=x+(i-1)*.24
        ax.bar(xx,vs,.22,color=COLORS[i],label=NAMES[i])
        for xp,v in zip(xx,vs):ax.text(xp,v+.065,f'{v:.3f}',ha='center',fontsize=12)
    ax.set_xticks(x);ax.set_xticklabels(['第1轮','第2轮','第3轮','第4轮']);ax.set_ylim(0,5);clean(ax,'每轮耗时','CCT（ms）');ax.legend(frameon=False,ncol=3,loc='upper left')
    save(root,f,'A2A_round_CCT')

    f=figure('真实物理出口：队列更深，但不均衡指标并非一致恶化','共同窗口 0–11.1ms｜64条 Spine→Leaf出口、PG3｜组内八路径计算；CV按活跃Leaf-bin等权',
        '队列按驻留时间积分，含服务中的数据包，不是ingress PG/MMU占用；P95仅指100µs均值的分位数。精确瞬时P95/越水线时长待验证。')
    gs=f.add_gridspec(2,2,left=.09,right=.96,bottom=.14,top=.81,hspace=.5,wspace=.3)
    ax=f.add_subplot(gs[0,0]);x=np.arange(3)
    for j,(key,title,alpha) in enumerate([('mean_egress_KiB','时间均值',1),('P95_of_100us_mean_KiB','P95（100µs均值）',.45)]):
        vals=[scope[l][key] for l in LABELS];ax.bar(x+(j-.5)*.30,vals,.28,color=COLORS,alpha=alpha,label=title)
        for xx,v in zip(x+(j-.5)*.30,vals):ax.text(xx,v+30,f'{v:.0f}',ha='center',fontsize=11)
    ax.set_xticks(x);ax.set_xticklabels(NAMES,fontsize=11);clean(ax,'a  出口队列：均值与分箱长尾','队列（KiB）');ax.set_ylim(0,1450);ax.legend(frameon=False,fontsize=11,loc='upper left')
    ax=f.add_subplot(gs[0,1]);bars(ax,[scope[l]['mean_Q_spread_of_bin_means_KiB'] for l in LABELS],
        'b  八路径均值队列的 spread','平均 spread（KiB）','.1f')
    ax=f.add_subplot(gs[1,0]);bars(ax,[scope[l]['mean_CV_data_util'] for l in LABELS],
        'c  真实出口数据利用率 CV','CV（无量纲）','.3f')
    ax=f.add_subplot(gs[1,1]);bars(ax,[scope[l]['peak_egress_KiB']/1024 for l in LABELS],
        'd  同窗口真实队列峰值','峰值（MiB）','.2f')
    save(root,f,'Path_congestion_comparison')

    heat=rows(root,'hot_leaf_heatmap');leaf=int(heat[0]['leaf']);vmax=max(r['mean_egress_KiB'] for r in heat)
    f=figure(f'同一热点 Leaf {leaf}：八条真实物理出口队列','统一规则：HG100共同窗口八路径时间平均队列最高的Leaf；三组使用相同物理链路与色标',
        '颜色为每100µs的时间平均egress PG3线队列；不是瞬时轨迹。深色/浅色同时存在不等于所有空闲容量都可被端侧回收。')
    gs=f.add_gridspec(3,1,left=.11,right=.88,bottom=.14,top=.82,hspace=.4)
    for i,l in enumerate(LABELS):
        ax=f.add_subplot(gs[i]);matrix=np.zeros((8,111))
        for r in heat:
            if r['label']==l:matrix[int(r['spine']),round(r['start_ms']*10)]=r['mean_egress_KiB']
        im=ax.imshow(matrix,aspect='auto',origin='lower',extent=(0,11.1,-.5,7.5),cmap='YlOrRd',vmin=0,vmax=vmax,interpolation='nearest')
        ax.set_yticks(range(8));ax.set_yticklabels([f'S{s}→L{leaf}' for s in range(8)],fontsize=10)
        ax.set_title(NAMES[i],loc='left',fontsize=14,weight='bold');ax.set_xlabel('仿真时间（ms）',fontsize=11)
    cb=f.colorbar(im,cax=f.add_axes([.90,.15,.015,.65]));cb.set_label('100µs平均队列（KiB）',fontsize=12)
    save(root,f,'Path_queue_heatmap')

    f=figure('GLB远端状态：缓存仍有效，但100µs下明显更旧','左：A2A共同窗口候选评分查询｜中：A2A全业务质量分布｜右：W1机制证据，不是A2A错误总数',
        'QueueError均值/P95/P99：待验证（无同查询时刻的真实远端队列联合记录）。年龄分位只能给原直方图区间；不以年龄单独证明错误选路。')
    ax=f.add_axes([.08,.26,.27,.50]);hist=rows(root,'age_histogram');palette=plt.cm.Blues(np.linspace(.18,.92,7));left=np.zeros(2)
    labels=['<1','1–5','5–10','10–15','15–30','30–100','≥100']
    for j in range(7):
        vals=[next(r['fraction']*100 for r in hist if r['label']==l and r['scope']=='common' and r['lower_us']==[0,1,5,10,15,30,100][j]) for l in LABELS[1:]]
        ax.barh([1,0],vals,left=left,color=palette[j],height=.36,label=labels[j]);left+=vals
    ax.set_yticks([1,0]);ax.set_yticklabels(['GLB15','GLB100']);ax.set_xlim(0,100);ax.set_ylim(-.7,1.7);ax.set_xlabel('有效缓存候选查询占比（%）');clean(ax,'a  实际缓存年龄分布')
    for y,l in zip([1,0],LABELS[1:]):ax.text(0,y+.30,f"均值 {ages[l]['age_mean_us']:.2f}µs",fontsize=14,weight='bold')
    ax.legend(title='年龄区间（µs）',fontsize=10,title_fontsize=11,ncol=3,loc='upper left',bbox_to_anchor=(-.02,-.17),frameon=False)
    ax=f.add_axes([.43,.26,.22,.50]);grades={r['label']:r for r in rows(root,'quality_levels')};bottom=np.zeros(2)
    for j,color in enumerate(['#DCE4EC','#94BDCF','#E8BE83','#C95C52']):
        vals=[grades[l][f'level{j}_fraction']*100 for l in LABELS[1:]];ax.bar([0,1],vals,bottom=bottom,width=.5,color=color,label=f'等级{j}');bottom+=vals
    ax.set_xticks([0,1]);ax.set_xticklabels(['GLB15','GLB100']);ax.set_ylim(0,112);clean(ax,'b  实际评分等级','候选查询占比（%）');ax.legend(frameon=False,fontsize=10,ncol=2,loc='upper center',bbox_to_anchor=(.5,-.12))
    ev=[r for r in rows(root,'W1_remap_evidence') if r['category']=='post_SKIP_counterfactual_selection'];ev={r['label']:r for r in ev}
    ax=f.add_axes([.74,.54,.21,.23]);bars(ax,[ev[l]['feedback_packets'] for l in LABELS[1:]],'c  W1：旧状态选择证据','条件子集报文数','.0f',names=['GLB15','GLB100'])
    for bar,c in zip(ax.patches,COLORS[1:]):bar.set_facecolor(c)
    ax=f.add_axes([.74,.19,.21,.23]);bars(ax,[ev[l]['QPs'] for l in LABELS[1:]],'受影响QP（W1条件子集）','不同QP数','.0f',names=['GLB15','GLB100'])
    for bar,c in zip(ax.patches,COLORS[1:]):bar.set_facecolor(c)
    save(root,f,'GLB_remote_staleness')

    f=figure('NSCC：受限QP更少，但长尾等待更深、更久',config,
        '独立cwnd限制=仅cwnd不足，排除PSN/PFC/NIC忙/无应用数据。累计等待是QP时间总和，不是CCT。非CC等待可重叠，不能相加。')
    gs=f.add_gridspec(2,3,left=.075,right=.96,bottom=.15,top=.81,wspace=.38,hspace=.55)
    ax=f.add_subplot(gs[0,0]);x=np.arange(3)
    for j,(key,alpha) in enumerate([('MD',1),('QA',.45)]):
        vals=[cc[l][key]/1000 for l in LABELS];ax.bar(x+(j-.5)*.28,vals,.26,color=COLORS,alpha=alpha,label=key)
        for xx,v in zip(x+(j-.5)*.28,vals):ax.text(xx,v+9,f'{v:.1f}',ha='center',fontsize=10)
    ax.set_xticks(x);ax.set_xticklabels(['MRC','GLB15','GLB100']);clean(ax,'a  普通MD与QA','动作次数（千次）');ax.set_ylim(0,500);ax.legend(frameon=False,ncol=2,fontsize=11)
    ax=f.add_subplot(gs[0,1]);bars(ax,[cc[l]['N4']/1000 for l in LABELS],'b  独立cwnd受限人群','不同QP（千个）','.2f',names=['MRC','GLB15','GLB100'])
    ax=f.add_subplot(gs[0,2]);bars(ax,[cc[l]['independent_cwnd_QP_ms']/1000 for l in LABELS],'c  独立cwnd累计等待','累计等待（QP·s）','.3f',names=['MRC','GLB15','GLB100'])
    ax=f.add_subplot(gs[1,0]);x=np.arange(4)
    for i,l in enumerate(LABELS):
        vals=[cc[l][key] for key in ('wait_P50_us','wait_P95_us','wait_P99_us','wait_max_us')];ax.bar(x+(i-1)*.24,vals,.22,color=COLORS[i],label=['MRC','GLB15','GLB100'][i])
    ax.set_xticks(x);ax.set_xticklabels(['P50','P95','P99','最大']);clean(ax,'d  单QP等待长尾（全部QP）','独立等待（µs）');ax.legend(fontsize=9,ncol=3,frameon=False)
    ax=f.add_subplot(gs[1,1]);x=np.arange(3)
    for i,l in enumerate(LABELS):ax.bar(x+(i-1)*.24,[cc[l][k]/1000 for k in ('PSN_QP_ms','PFC_QP_ms','NIC_busy_QP_ms')],.22,color=COLORS[i])
    ax.set_xticks(x);ax.set_xticklabels(['PSN','PFC','NIC忙']);clean(ax,'e  非CC限制（可重叠）','累计等待（QP·s）')
    ax=f.add_subplot(gs[1,2]);ax.axis('off');ax.set_title('f  连续调窗/发包曲线：待验证',loc='left',fontsize=15,weight='bold')
    ax.text(0,.78,'未保存连续cwnd及逐QP发送速率，\n不连造曲线。',fontsize=14,va='top')
    ax.text(0,.40,'最后完成QP自身无MD/QA；\n延迟可沿关键lane的前序QP\n传递到后续启动与barrier。',fontsize=14,va='top',color=MUTED)
    save(root,f,'NSCC_CC_impact')

    lane=rows(root,'critical_lanes');f=figure('Barrier：末尾QP不降窗，不代表前序CC等待无影响','实际P8关键lane，逐轮独立统计；不是连续cwnd/发包轨迹，也不是QA-no-cut反事实',
        '关键lane的QP依次启动，lane内等待无跨QP重叠；但这些等待仍不能直接等同于移除QA可获得的CCT收益。')
    ax=f.add_axes([.09,.22,.52,.56]);x=np.arange(4)
    for i,l in enumerate(LABELS):
        vs=[sum(r['independent_cwnd_us'] for r in lane if r['label']==l and r['round']==rnd)/1000 for rnd in range(1,5)]
        ax.bar(x+(i-1)*.24,vs,.22,color=COLORS[i],label=NAMES[i])
        for xx,v in zip(x+(i-1)*.24,vs):ax.text(xx,v+.04,f'{v:.2f}',ha='center',fontsize=11)
    ax.set_xticks(x);ax.set_xticklabels(['第1轮','第2轮','第3轮','第4轮']);clean(ax,'关键lane内累计独立cwnd等待','等待（ms）');ax.set_ylim(0,3.1);ax.legend(frameon=False,ncol=3,fontsize=11)
    ax=f.add_axes([.68,.20,.29,.60]);ax.axis('off')
    ax.text(0,.93,'HG100 第1轮前序QP1685',fontsize=17,weight='bold')
    ax.text(0,.78,'FCT：1591.848µs\n独立cwnd等待：1115.500µs\nQA 30次，普通MD 17次',fontsize=16,linespacing=1.7)
    ax.text(0,.41,'一次已记录QA（离散事件）\n3013.590µs：5593.6 → 4160B\n3014.243µs：首次独立cwnd空档',fontsize=14,linespacing=1.7)
    ax.text(0,.13,'真实ECN/RTT、QA动作有记录；\n该包远端缓存→Top4链仍不完整。',fontsize=13,color=MUTED)
    save(root,f,'NSCC_barrier_lane_evidence')

    times=rows(root,'W1_timeline');f=figure('W1离散事件：端侧动作早于本次GCN有效修正','同一真实物理出口S3→Leaf4、QP8；不是A2A总体时间线',
        '100µs是最短发送间隔，不是固定传播时延。仅画已记录事件；没有补造连续队列或缓存曲线。')
    ax=f.add_axes([.26,.15,.66,.67]);times=sorted(times,key=lambda r:r['time_us'])
    ax.scatter([r['time_us'] for r in times],range(len(times)),s=90,c=['#285A86']*len(times),zorder=3)
    for i,r in enumerate(times):ax.text(r['time_us']+.65,i,f"{r['time_us']:.3f}",va='center',fontsize=13)
    ax.set_yticks(range(len(times)));ax.set_yticklabels([r['event'] for r in times]);ax.invert_yaxis();ax.set_xlim(160,216);ax.set_xlabel('仿真时间（µs）');ax.grid(axis='y',color='#E4E9EF');clean(ax,'真实事件时间点')
    save(root,f,'W1_remote_timeline')

    f=figure('端侧已有MRC：GLB-100仍可能损害全局性能',config,
        '共同窗口0–11.1ms的物理出口指标；完整四轮CCT。单seed条件性结论，不等于GLB必然更差或全部损失均由CC造成。')
    ax=f.add_axes([.07,.31,.24,.46]);bars(ax,[cct[l]['CCT_ms'] for l in LABELS],'四轮总CCT','CCT（ms）','.3f',names=['MRC','GLB15','GLB100'])
    ax.text(2,19.1,'+48.75%',ha='center',fontsize=20,color=COLORS[2],weight='bold')
    ax=f.add_axes([.40,.31,.23,.46]);bars(ax,[scope[l]['mean_CV_data_util'] for l in LABELS],'物理出口利用率不均衡','八路径CV（无量纲）','.3f',names=['MRC','GLB15','GLB100'])
    ax=f.add_axes([.73,.56,.22,.22]);bars(ax,[cc[l]['N4']/1000 for l in LABELS],'NSCC：人群与等待分开看','受限QP（千个）','.1f',names=['MRC','GLB15','GLB100'])
    ax=f.add_axes([.73,.27,.22,.19]);bars(ax,[cc[l]['independent_cwnd_QP_ms']/1000 for l in LABELS],'','累计等待（QP·s）','.2f',names=['MRC','GLB15','GLB100'])
    f.text(.07,.16,'100/120µs下，路径分配更不均衡，原始A2A CCT增加48.75%。',fontsize=20,weight='bold')
    f.text(.07,.10,'受限QP更少，但等待更深更久；局部冲突、CC限制与整体损失不能自动画等号。',fontsize=17,color=MUTED)
    save(root,f,'PPT_summary_1920x1080')
    manifest=json.loads((root/'manifest.json').read_text())
    manifest['figures']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.suffix in ('.png','.svg','.pdf')}
    manifest['png_size']=[1920,1080];manifest['plot_script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Rendered',len(list(root.glob('*.png'))),'figures in PNG/SVG/PDF')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args()
    with warnings.catch_warnings(record=True) as ws:
        warnings.simplefilter('always');draw(a.root)
        missing=[str(w.message) for w in ws if 'Glyph' in str(w.message) and 'missing' in str(w.message)]
        if missing:raise RuntimeError('Missing font glyphs: '+str(missing[:5]))
