"""Compare the corrected 10QP diagnostics with immutable original results."""
import csv
import json
from pathlib import Path
import run_single_flow_model as m

BASE=Path(__file__).resolve().parent
OUT=BASE/'results/headroom-xon-fix-20261124'


def normalized(task):
    args=list(task['argv']);args[0]='BINARY'
    args[args.index('--traffic-csv')+1]='TRAFFIC'
    return args


def main():
    assert m.read(OUT/'STATUS.json')['complete']
    rows=[]
    for cc,old in [('dcqcn',BASE/'results/ten-qp-dcqcn-model-20261123'),
                   ('dctcp',BASE/'results/ten-qp-dctcp-model-20261122')]:
        new=OUT/cc
        assert normalized(m.read(old/'main/TASK.json'))==normalized(m.read(new/'main/TASK.json'))
        assert m.sha(old/'main/TRAFFIC.csv')==m.sha(new/'main/TRAFFIC.csv')
        assert m.read(old/'main/CHECK.json')['checks']['resolved_config']==m.read(new/'main/CHECK.json')['checks']['resolved_config']
        assert m.read(new/'EQUIVALENCE.json')['exact_flows_summary_budget_pause_paths']
        for label,d in [('before',old),('after',new)]:
            check=m.read(d/'main/CHECK.json');s=check['checks']['summary'];b=check['checks']['budget_status'];p=check['checks']['pause_summary']
            with (d/'XON_PG_EVENTS.csv').open() as f:events=list(csv.DictReader(f))
            off=next(e for e in events if e['event']=='switch_mmu_xoff')
            on=next(e for e in events if e['event']=='switch_mmu_xon')
            assert b['run_valid'] and b['final_drained']
            rows.append(dict(cc=cc,version=label,first_xoff_us=float(off['time_us']),
                first_xon_us=float(on['time_us']),first_pause_generated_us=float(on['time_us'])-float(off['time_us']),
                occupancy_at_xon_bytes=int(on['occupancy']),xon_threshold_bytes=int(float(on['xon'])),
                fabric_pause_link_us=p['fabric_pause_link_us'],source_nic_pause_link_us=p['source_nic_pause_link_us'],
                nic_last_hop_pause_link_us=p['nic_last_hop_pause_link_us'],
                last_ack_us=max(e['time_us'] for e in check['flows']),
                unique_bytes=s['delivered_unique_bytes'],rto=s['rto_events'],retransmit_bytes=s['retransmit_bytes'],
                run_valid=b['run_valid'],final_drained=b['final_drained']))
    with (OUT/'COMPARISON.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    table=['|CC|版本|首次XOFF μs|首次XON μs|XON时PG字节|Fabric PAUSE link-μs|源NIC被暂停 μs|最后ACK μs|',
           '|---|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        table.append('|{cc}|{version}|{first_xoff_us:.5f}|{first_xon_us:.5f}|{occupancy_at_xon_bytes}|{fabric_pause_link_us:.3f}|{source_nic_pause_link_us:.3f}|{last_ack_us:.3f}|'.format(**r))
    text='''# Headroom/XON记账修正验收

## 修正范围

原实现按每个包入队时保存的Reserve/Shared/Headroom标签释放缓存，
同时要求Headroom为0才能XON。FIFO尾部的Headroom包造成低于XON仍持续暂停。
新实现对同一ingress PG按Headroom→Shared→Reserve顺序扣减，
不改变实际FIFO顺序、物理容量、准入函数、CC、ECN、NIC或PFC水线。
Headroom归零和低于动态XON两个条件都保留，滞回仍为32KiB。

当前主源码默认alpha=1/8不变；用于配对的冻结OS1诊断仍为alpha=1/16。
不能只删除Headroom检查，也不能继续用包的历史分配标签扣减新计数。

## 配对复测

64 NIC OS1，单源NIC0→NIC56，同路径10QP，每QP128MiB，400G物理链路；
129μs起NIC消费400→200G，持续整个通信。No Trim，出队ECN。
已逐项核对命令参数、流量CSV和resolved_config完全一致（只替换二进制及输出路径）。
冻结源码快照只改main.cpp中的释放函数、调用点及cassert包含。
每个CC额外做observer-off等价性检查，未运行正式性能矩阵。

'''+ '\n'.join(table)+'''

XOFF/XON是目的Leaf生成PFC状态变化的时刻；上游收到帧还有实际传播延迟。
Fabric PAUSE只统计交换机间链路，源NIC与最后一跳NIC暂停单独列出。
全程暂停总量不能从前729μs图推算，也不预设修正后累计量一定下降。

## 正确性

两个CC均唯一交付10×128MiB，全部QP完成、物理资源最终排空、run_valid=true。
每个CC的observer-on/off在逐流完成时间、summary、budget、pause和路径上严格相等。
详细数值见COMPARISON.csv，具体守恒检查见各main/CHECK.json。

生产回归：Headroom优先释放/非空XON/历史标签不下溢/跨池扣减/PG隔离通过；
OPS、REPS、MP-RDMA网络冻结用例通过；5项出队ECN测试通过；
CC/OPS/FC/EventResume/BatchedResume C++测试通过。
已有ingress-margin集成用例因当前主程序不接受--trim-ingress-rho失败；
修正前备份二进制也同样失败，不计为本次通过项，也未改该参数接口。

## 历史结果使用限制

所有旧结果和二进制保留。发生Headroom占用且受延迟XON影响的旧曲线、
Fabric PAUSE与业务性能结论需要重新验证；不能仅靠原有守恒通过证明PFC语义正确。
没有触发该条件的结果不能一概判废，也不在本轮擅自重跑历史矩阵。

图：dcqcn/THREE_METRICS_XON.png、dctcp/THREE_METRICS_XON.png。
逐事件：各目录XON_PG_EVENTS.csv；速率及状态：XON_RATE_1US.csv、XON_STATE_025US.csv。
'''
    (OUT/'COMPARISON.md').write_text(text)
    print(text)


if __name__=='__main__':main()
