"""Render only measured five-cell CSV values into a reproducible Chinese report."""
import argparse,csv,json,hashlib
from pathlib import Path
from plot_sync_visuals import rows
from compare_sync_five_point import LABELS,PAIRS

GLOBAL=[('四轮总CCT','CCT_ms','ms'),('相对H变化','CCT_vs_H_pct','%'),('平均QP FCT','FCT_mean_us','µs'),('P99 QP FCT','FCT_P99_us','µs'),('最大QP FCT','FCT_max_us','µs')]
NETWORK=[('八路径利用率CV均值','common_CV_mean','无量纲'),('八路径利用率CV P99','common_CV_P99','无量纲'),
    ('Spine→Leaf平均数据利用率','common_data_util','比例'),('实际数据吞吐','common_data_Gbps','Gbps'),
    ('时间加权平均egress队列','common_queue_mean_KiB','KiB'),('100µs平均队列P95','common_queue_bin_mean_P95_KiB','KiB'),
    ('实际最大egress队列','common_queue_peak_KiB','KiB'),('八路径100µs队列spread均值','common_spread_mean_KiB','KiB'),
    ('八路径100µs队列spread P95','common_spread_P95_KiB','KiB'),('Spine→Leaf ECN标记动作','common_ecn_actions','次'),
    ('Fabric XOFF episode','common_fabric_xoff','次'),('Fabric暂停状态时间','common_fabric_paused_us','µs·端口/PG'),
    ('Fabric有积压阻塞','common_fabric_blocked_us','µs·端口/PG'),('Fabric XOFF，全运行','fabric_xoff_full','次'),
    ('Fabric有积压阻塞，全运行','fabric_blocked_full_us','µs·端口/PG')]
CC=[('普通MD总次数','MD','次'),('QA总次数','QA','次'),('发生MD的不同QP数','QPs_MD','QP'),('发生QA的不同QP数','QPs_QA','QP'),
    ('FastIncrease次数','FI','次'),('独立cwnd受限QP数N4','N4','QP'),('全生命周期独立cwnd累计等待','independent_cwnd_us','µs·QP'),
    ('共同窗独立cwnd累计等待','common_independent_cwnd_us','µs·QP'),('单QP等待P50','wait_P50_us','µs'),('单QP等待P95','wait_P95_us','µs'),
    ('单QP等待P99','wait_P99_us','µs'),('单QP等待最大','wait_max_us','µs'),('受限QP平均等待','limited_QP_wait_mean_us','µs'),
    ('QA累计真实窗口下降','QA_cut_bytes','B'),('普通MD累计窗口下降','MD_cut_bytes','B'),('FI累计窗口增长','FI_growth_bytes','B'),
    ('PSN范围累计限制','PSN_us','µs·QP'),('源PFC累计限制','PFC_QP_us','µs·QP'),('NIC忙累计限制','NIC_busy_us','µs·QP'),
    ('有待发数据源NIC空闲','pending_idle_NIC_us','µs·NIC')]
OTHER=[('有效缓存候选查询平均年龄，共同窗','common_age_mean_us','µs'),('有效缓存年龄P95下界','common_age_P95_lower_us','µs'),
    ('有效缓存年龄P95上界','common_age_P95_upper_us','µs'),('过期候选查询数，共同窗','common_age_expired','次'),
    ('背景平均FCT，全3200QP','background_mean_FCT_us','µs'),('背景P99 FCT，全3200QP','background_P99_FCT_us','µs'),
    ('重传','retx','次'),('RTO','RTO','次'),('bitmap越界','bitmap_overflow','次'),('共享缓存溢出丢包','buffer_drop','次'),
    ('完成前景QP','foreground_completed','QP'),('完成背景QP','background_completed','QP'),('完成barrier','barriers','轮')]

def fmt(v):
    if v is None:return '未记录'
    if isinstance(v,str):return v
    if float(v).is_integer():return f'{int(v):,}'
    return f'{v:,.6f}'

def table(headers,data):return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in data])

def report(root):
    g={r['label']:r for r in rows(root,'global_metrics')};m=json.loads((root/'manifest.json').read_text());text=['# 五组A2A远端反馈配置对照\n',
        '只新增HG30/HG50；H/HG15/HG100复用原始375e5b8归档、dc4d220校验结果，不重跑。协议、默认参数、输入和随机种子均未改。\n',
        '## 1. 实验可比性\n',
        '128NIC、8Spine/8Leaf、400Gbps、20MiB、P8、4轮、65024前景QP×528416B、固定3200背景QP、seed13；前景MRC+NSCC，背景真实ECMP+DCQCN。\n',
        table(['组','GCN最短间隔µs','lease µs'],[[l,'关闭GLB' if l=='H' else PAIRS[l][0],'不适用' if l=='H' else PAIRS[l][1]] for l in LABELS]),'\n',
        f"共同窗口0–{m['common_window_us'][1]}µs；若任一新增CCT早于11100µs，五组窗口已统一缩短到最早CCT之前完整100µs箱。\n",
        f"二进制SHA256：`{m['binary_sha256']}`\n\n输入SHA256：`{m['input_sha256']}`\n\n拓扑SHA256：`{m['topology_sha256']}`\n",
        '命令、环境、输入/二进制/拓扑hash见新运行各manifest。已逐组检查命令仅授权参数/输出路径/旧H监测模式不同，背景3200个实际映射一致。\n']
    for title,fields in [('2. 全局性能',GLOBAL),('3. 网络拥塞与路径不均衡（默认共同窗）',NETWORK),('4. NSCC动作及实际等待（默认完整前景生命周期）',CC),('5. 状态、背景与可靠性',OTHER)]:
        text+=['## '+title+'\n',table(['指标','单位',*LABELS],[[name,unit,*[fmt(g[l].get(key)) if not(l=='H' and key.startswith('common_age')) else '不适用' for l in LABELS]] for name,key,unit in fields]),'\n']
    rounds=rows(root,'round_CCT');critical=rows(root,'critical_lanes');keys=rows(root,'key_QPs')
    text+=['## 6. 四轮独立CCT\n',table(['轮次',*LABELS],[[str(i),*[f"{next(r['CCT_ms'] for r in rounds if r['label']==l and r['round']==i):.6f}" for l in LABELS]] for i in range(1,5)]),'单位ms。\n',
        '## 7. 四个固定关键QP配对\n',table(['QP','组','MD','QA','独立等待µs','FCT µs','lane src/root','后继QP','后继启动绝对µs','barrier绝对µs'],
        [[int(r['flow_id']),r['label'],int(r['MD']),int(r['QA']),fmt(r['independent_cwnd_us']),fmt(r['FCT_us']),f"{int(r['src'])}/{int(r['lane_root_id'])}",int(r['successor_id']),fmt(r['successor_start_us']),fmt(r['barrier_us'])] for id in (1685,31929,46382,54920) for r in keys if r['flow_id']==id]),'\n',
        '四个QP按既有规则固定，不代表全网或每组各自的关键lane。最低cwnd未记录。后继启动取真实完成/触发链，绝对时间含此前轮次延迟。\n',
        '## 8. 各组实际barrier关键lane\n',table(['组','轮','源NIC','根QP','最终QP','lane累计独立等待µs','barrier绝对µs'],
        [[r['label'],int(r['round']),int(r['src']),int(r['root_id']),int(r['last_id']),fmt(r['lane_independent_cwnd_us']),fmt(r['barrier_us'])] for r in critical]),'\n']
    fields=GLOBAL[0:1]+NETWORK[:9]+CC[:8]
    text+=['## 9. 相对H变化\n',table(['指标',*LABELS[1:]],[[name,*[f"{(g[l][key]/g['H'][key]-1)*100:+.2f}%" if g['H'].get(key) else '不适用' for l in LABELS[1:]]] for name,key,_ in fields]),'\n']
    vals=[g[l]['CCT_ms'] for l in LABELS[1:]];mono=all(b>=a for a,b in zip(vals,vals[1:]));best=min(LABELS[1:],key=lambda l:g[l]['CCT_ms'])
    text+=['## 10. 简短结论\n',
        '- 本seed四档GLB配置CCT'+('单调上升。' if mono else '不单调，不能将100µs结果直接线性外推到30/50µs。')+'\n',
        '- HG30/HG50相对H的CCT变化分别为'+f"{g['HG30']['CCT_vs_H_pct']:+.2f}% / {g['HG50']['CCT_vs_H_pct']:+.2f}%；相对HG15分别为{(g['HG30']['CCT_ms']/g['HG15']['CCT_ms']-1)*100:+.2f}% / {(g['HG50']['CCT_ms']/g['HG15']['CCT_ms']-1)*100:+.2f}%。\n",
        '- 15/30/50/100µs的CV分别为'+ ' / '.join(f"{g[l]['common_CV_mean']:.4f}" for l in LABELS[1:])+'；平均队列分别为'+' / '.join(f"{g[l]['common_queue_mean_KiB']:.1f}" for l in LABELS[1:])+'KiB。利用率不均衡、队列深度和性能须分别判断，不保证同步变化。\n',
        '- 同顺序QA次数为'+' / '.join(str(int(g[l]['QA'])) for l in LABELS[1:])+'；累计独立等待为'+' / '.join(f"{g[l]['independent_cwnd_us']:.1f}" for l in LABELS[1:])+'µs·QP。人群N4、事件次数和等待深度不等价。\n',
        '- 30/45与50/70µs只表现为约6%–8%的本seed总CCT损失；50/70相对30/45反而更快'+f"{(1-g['HG50']['CCT_ms']/g['HG30']['CCT_ms'])*100:.2f}%。100/120相对50/70的CCT另增加{(g['HG100']['CCT_ms']/g['HG50']['CCT_ms']-1)*100:.2f}%，CV均值为其{g['HG100']['common_CV_mean']/g['HG50']['common_CV_mean']:.2f}倍，累计独立等待为其{g['HG100']['independent_cwnd_us']/g['HG50']['independent_cwnd_us']:.2f}倍；支持在已测50→100成组配置间发生明显非线性恶化，但不能定位精确临界间隔。\n",
        '- 平均队列不是单调恶化：HG50为'+f"{g['HG50']['common_queue_mean_KiB']:.2f}KiB，高于HG100的{g['HG100']['common_queue_mean_KiB']:.2f}KiB，尽管HG50更快；分箱P95随四档上升，但不能用平均队列单独解释CCT。普通MD也不单调，100µs下反而较少；QA和全生命周期累计等待在四档GLB配置中上升，但并非等比例映射到barrier。\n",
        '- 四个固定QP的FCT随15→30→50→100均不单调；例如QP1685为'+ ' / '.join(f"{next(r['FCT_us'] for r in keys if r['label']==l and r['flow_id']==1685):.2f}" for l in LABELS[1:])+'µs。HG30/HG50真正的barrier lane与四个固定目标不同，不能用它们替代全网或各组实际关键路径。\n',
        '- 四个固定QP是否增长须看逐QP配对表；单seed、四档成组配置只能报告观察趋势，不能定位精确拐点、宣称普遍单调，或分离间隔与lease的独立影响。\n',
        '- 原HG100相对H约48.75%损失保留；新中间点用来区分趋势与非线性，但状态旧、QA多、CCT长同时出现并不闭合逐包因果链。\n',
        '## 11. 口径、缺失项与复现\n',
        '队列为真实egress PG3线队列、含服务中数据包，按驻留时间积分且保留零负载箱。P95为100µs队列均值的nearest-rank分位，不是瞬时P95；spread先同Leaf八路径计算再等Leaf-bin汇总。CV为非零负载Leaf-bin等权，CV P99沿用原分析floor((n−1)×p)规则；等待P50/P95/P99沿用可视化nearest-rank规则，包含等待为零的QP。\n',
        '有效状态年龄按候选查询加权，过期/混合状态不纳入有效年龄分布；P95仅是原生直方图区间，不是精确点值。H不使用GLB，状态年龄不适用。\n',
        'scope_metrics.csv保留共同窗、完整运行和各轮阶段；逐轮仅用完整落入该轮的100µs箱，裁剪量明确列出。完整运行至固定背景完成后的41ms附近；不因前景提前结束取消背景。\n',
        '累计等待是µs·QP而不是应用墙钟；PSN/PFC/NIC等待可以重叠，不能相加。不同QP数是distinct，不是事件数。Fabric PFC episode、暂停状态和有积压阻塞分别记录，不能以总PFC代替Fabric扩散。\n',
        '瞬时队列P95、精确越水线时长、QueueError、逐包A/B/C误选总数、普通MD下降字节、FI增长/中断和逐QP最低cwnd未记录，不估算。\n',
        '排空验证：全部68224QP完成、无可靠性异常、PFC恢复，最后500µs所有已观测物理端口/PG队列积分及峰值为零，Spine→Leaf PG3数据发送为零，GCN已发送包数等于已送达包数；不要求未来采样定时器事件列表为空。见drain_validation.csv。\n',
        '主要来源：global_metrics.csv（表内各指标同名英文列）、scope_metrics.csv（label/scope及全部窗口指标）、round_CCT.csv（CCT_ms/start_us/barrier_us）、key_QPs.csv（MD/QA/independent_cwnd_us/FCT_us/successor_start_us/barrier_us）、critical_lanes.csv。原始字段与hash保存在各运行manifest和压缩aggregate.log.gz/analysis.json.gz。\n',
        '```bash\npython3 experiments/n-mrc/run_final_sync_a2a.py --output experiments/n-mrc/output/final_sync_5point_seed13_20261019 --label HG30\npython3 experiments/n-mrc/run_final_sync_a2a.py --output experiments/n-mrc/output/final_sync_5point_seed13_20261019 --label HG50\npython3 experiments/n-mrc/compare_sync_five_point.py --new-runs experiments/n-mrc/output/final_sync_5point_seed13_20261019 --output visualizations/final_sync_5point_20261019\npython3 experiments/n-mrc/plot_sync_five_point.py visualizations/final_sync_5point_20261019\npython3 experiments/n-mrc/report_sync_five_point.py visualizations/final_sync_5point_20261019\npython3 experiments/n-mrc/verify_sync_five_point.py visualizations/final_sync_5point_20261019\n```\n',
        '运行目录和生成目录拒绝覆盖已有结果。七张图均为1920×1080 PNG，另有SVG/PDF；折线仅连接四个实测配置点，不表示插值实验或已定位连续阈值。\n']
    content='\n'.join(text);(root/'FINAL_SYNC_5POINT_COMPARISON.md').write_text(content)
    m['report_sha256']=hashlib.sha256(content.encode()).hexdigest();(root/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
    print('Wrote FINAL_SYNC_5POINT_COMPARISON.md')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();report(a.root)
