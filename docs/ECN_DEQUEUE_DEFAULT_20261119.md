# ECN默认冻结：出队概率标记

日期：2026-11-19。用户确认将默认逻辑改为出队标记；未运行性能矩阵。

## 实际执行语义

数据帧通过真实PFC、序列化器及发送资格检查，获得发送机会后：

1. 从出口队列移除当前帧，释放原有MMU占用。
2. 读取该出口剩余完整数据队列的实际内存字节数。
3. 执行ECN概率判断，随后沿真实链路发送。

`q <= Kmin`不标记；`Kmin < q <= Kmax`以
`Pmax * (q-Kmin)/(Kmax-Kmin)`标记；`q > Kmax`必标。
Kmin=Kmax时无概率斜坡，不产生除零。

按端口维护由ECN seed初始化的SplitMix64计数式伪随机序列，每个决策消耗一个新样本。
重传同一PSN不会复用其旧样本；同seed、相同事件序列可复现。不改变LB的随机流。

源Leaf上行、Spine下行和目的Leaf下行均由同一出队接线执行，保留现有
`--ecn-scope`和`--last-hop-ecn`开关；legacy接收路径同样改为出队。
本跳不清除上游CE；控制帧与Trimmed Header不新增本跳队列ECN标记。
已有显式Trim-induced CE选项语义不变，默认仍关闭。

冻结的是出队时机及概率抽样，不是复制整个ConWeave MMU：仍使用本模型的出口
数据总字节计数，未改成ConWeave的egress Shared-only计数。CC、PFC、NIC消费、
MMU分区、Kmin/Kmax/Pmax、Trimming判定不变。生产默认Ingress α仍为1/8，
此前单NIC α=1/16敏感性构建独立保留。

## 代码与测试

- `experiments/pretrim/src/main.cpp`：`maybe_mark_ecn`、`mark_switch_dequeue`、
  `switch_packet_transmit`的on-start回调；删除源Leaf、Spine、目的Leaf入队标记调用。
- `resolved_config.ecn_queue_sample = post_dequeue_data_memory_bytes`。
- `ecn_decision`记录出队phase、attempt、随机draw_index以及CE前后状态。
- `tests/test_dequeue_ecn.py`：实际出队事件/剩余队列匹配、PFC暂停无标记、
  fresh samples、上游CE保持、同seed可复现与可靠排空。
- `test_source_ecn.py`、`test_last_hop_ecn.py`：ECN覆盖及开关。
- `test_network.py`：OPS、MP-RDMA、REPS四流小型可靠性及冻结时序回归。
- `test_window_cc.py`、`test_unordered_transport.py`、`test_cpp.py`：相关端侧机制回归。

新构建SHA256：`ceab92bc4b9652a08633ff1d8696e56d9968aac120ec11ca47da4566461ad3fb`。

构建、前后源码、旧/新回归预期及微型测试Trace位于：
`experiments/pretrim/results/dequeue-ecn-default-20261119/`。
`FROZEN.json`保存新构建身份，`MICRO_VALIDATION.json`保存三协议实际正确性检查。
旧正式结果未覆盖。旧时序预期因ECN语义变更更新，不能解释为性能验收结论。

## 上游依据

- [HPCC SwitchNotifyDequeue](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/master/simulation/src/point-to-point/model/switch-node.cc#L183-L205)
- [HPCC ShouldSendCN](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/master/simulation/src/point-to-point/model/switch-mmu.cc#L95-L105)
- [ConWeave SwitchNotifyDequeue](https://github.com/conweave-project/conweave-ns3/blob/main/src/point-to-point/model/switch-node.cc#L303-L329)
- [ConWeave ShouldSendCN](https://github.com/conweave-project/conweave-ns3/blob/main/src/point-to-point/model/switch-mmu.cc#L377-L388)
