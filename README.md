# PFC 扩散与 Event-driven Trimming 仿真

基于 htsim，研究接收端消费受限时，Leaf Event-driven Trimming 能否限制 PFC 向上游扩散、改善 Victim 通信，并量化受阻通信的裁剪与可靠恢复代价。

## 模型配置

- **网络**：128 NIC、8 Leaf、8 Spine，400 Gbit/s；链路传播 1 μs，额外交换流水线 0 ns。
- **包长**：MTU 4150 B，逻辑头 64 B，最大 Payload 4086 B；末包按实际长度计账。
- **交换机**：每台 20 MiB Buffer，含每物理端口 128 KiB headroom；动态 PFC `XOFF = 8192 B + shared_free / 8`，XOFF–XON 滞回 32 KiB（受 XON 下限约束）。
- **ECN**：常规 DCQCN 配置为 Kmin/Kmax 250/1500 KiB、Pmax=1；真实出队后按剩余数据队列概率标记，保留上游 CE。
- **端侧**：有限 NIC RX 与控制处理资源，真实 host 消费和 PFC；Unordered 接收、16K PSN 追踪、64-bit SACK、选择性重传及 pacing。
- **Hybrid 路由**：当前 A2A 主要使用 OPS、也可用 MP-RDMA 或 REPS，默认 CC 为 `dctcp_variant`，也可用`dcqcn`；背景长短流使用 per-flow ECMP/DCQCN。OPS 为每包随机 entropy 后哈希选路。

## Trimming 方案

预 Trimming 仅作用于收到真实下游 PFC PAUSE 的 Leaf 出口，在完整包准入前判断：

```text
出口 PAUSE 有效 && 队列内存占用 + 新包内存大小 > 水线
```

满足条件时裁剪 Payload，64 B Header 经控制队列到达接收端，触发 PRETRIM-NACK 和可靠重传。新发与重传使用相同条件，已排队的 Payload 不回收。当前 DCTCP 的有效裁剪 NACK 与普通 NACK 均按被 NACK 的 Payload 字节数降窗，最低为一个 MTU。

- **固定水线**：默认 100 KiB；`off` 关闭提前裁剪，`0` 在 PAUSE 期间裁剪所有新完整包。
- **ρ 自适应水线**：根据相关入口 PG 到 XOFF 的最小余量计算绝对水线；在 α=1/8 的冻结模型中，`K = floor(max(0, min_margin) × 8ρ / 9)`，不叠加当前出口队列占用。

## 负载与观测

常规 B3 包含两组 A2A、背景长流及周期突发短流，共 658 QP、约 235 MiB Payload。默认 NIC112/113 在 50–250 μs 停止 host 消费，由真实 RX 占用触发 PFC。

| 通信 | 组成 | 指标 |
|---|---|---|
| A2A-A | 18 NIC、306 QP，包含受阻 NIC112/113 | 完整 JCT |
| A2A-B | 16 个健康 NIC、240 QP | 完整 JCT |
| Victim | 发往同 Leaf 健康 NIC 的长短流 | 长、短流分别计算平均 FCT |
| Blocked | 发往受阻 NIC 的长短流 | 长、短流分别计算平均 FCT |

同时记录 Fabric PFC 暂停、裁剪、重传和 RTO，核对可靠交付、缓存守恒与最终排空。

# 实验运行

在仓库根目录执行。需要 Python 3、g++、make；绘图依赖 numpy、pandas、matplotlib、tabulate。专题实验需已有对应 `results/` 中的冻结构建和输入。

## 旧版 Victim 与 Permutation 实验

以下实验保留原冻结配置。较早批次之后调整了 XON 触发和 ECN 出队标记，旧 case 的部分现象及定量结果需在统一模型下复核；其中 `dequeue-ecn` 批次已采用出队标记，但不能据此认为也包含后续 XON 修正。

### ρ 自适应水线与固定水线 Victim 对照

```bash
python3 experiments/pretrim/run_victim_rho_dequeue_ecn.py
python3 experiments/pretrim/run_dequeue_rho_matrix.py
python3 experiments/pretrim/verify_dequeue_rho_matrix.py
```

观察不同 ρ、消费速率和暂停时长下的 Victim FCT、通信完成时间、PFC 暂停、裁剪与重传开销。

### Victim 消费速率对照

```bash
python3 experiments/pretrim/run_victim_dequeue_fourway.py
python3 experiments/pretrim/report_rho025_consume100_200.py
```

观察固定水线与自适应水线的差异，以及 ρ=0.25 时消费速率 100/200 Gbit/s 对完成时间和 PFC 扩散的影响。

### Permutation

```bash
python3 experiments/pretrim/run_adaptive_permutation.py
python3 experiments/pretrim/run_permutation_gamma01.py
python3 experiments/pretrim/run_permutation_immediate.py
```

观察受阻流与健康流 FCT、整体完成时间，以及水线更新时机对 PFC 和裁剪开销的影响。

## DCQCN 最近调优

```bash
python3 experiments/pretrim/studies/dcqcn-extra-stability-20261124/run.py
python3 experiments/pretrim/studies/dcqcn-extra-stability-20261124/report.py
```

观察降速幅度、恢复周期和 AI/HAI 对队列波动、吞吐及多 QP 公平性的影响。

## 最新单发送端观测：DCQCN / DCTCP_v / DCTCP_v + Trim

采用 **64 节点 OS1（无超售）、α_ingress=1/16** 拓扑。单 QP 基线与每源 10 QP 属于同一观测模块，各 QP 共享同一条 400 Gbit/s 物理链路。通过降低接收端消费速率触发真实 NIC PFC；无超售减少网络带宽瓶颈的干扰，多 QP 减少单个拥塞窗口对供给速率的限制，便于观察 NIC PFC 的影响。

统一比较 **DCQCN、DCTCP_v、DCTCP_v + Trim（ρ=0.25）**，观察三类指标：

1. **速率**：源端聚合发送、目的端到达/出口发送与 host 消费速率。
2. **队列与 Buffer**：目的 Leaf TX 积压及接收端缓存占用。
3. **PFC**：Ingress PG 占用、动态 XOFF/XON 门限及实际暂停/恢复时序。

单 QP 基线：

```bash
python3 experiments/pretrim/run_single_flow_pfc.py
python3 experiments/pretrim/report_single_flow_pfc.py
python3 experiments/pretrim/run_single_flow_model.py
python3 experiments/pretrim/run_single_flow_dcqcn_model.py
python3 experiments/pretrim/report_single_flow_dcqcn_model.py
```

10 QP 对照、XON 修正验证及 Trim 观测：

```bash
python3 experiments/pretrim/run_ten_qp_dctcp_model.py
python3 experiments/pretrim/run_ten_qp_dcqcn_model.py
python3 experiments/pretrim/run_headroom_xon_regression.py
python3 experiments/pretrim/plot_ten_qp_cc_three_metrics.py
python3 experiments/pretrim/run_ten_qp_rho025_four_panels.py
```

## 待复现：64 节点 OS1 Victim 实验

后续可沿用上述 **OS1、α_ingress=1/16、每源多 QP** 配置，在统一包含 XON 触发修正和 ECN 出队标记的模型下，复现无裁剪、固定水线和 ρ 自适应水线的 Victim 对照。重点复核 Victim FCT、PFC 扩散、队列积压及裁剪恢复代价。**此项尚未执行**，当前单发送端观测不能替代 Victim 实验结论。
