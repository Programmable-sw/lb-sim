# PFC 扩散与 Event-driven Trimming 仿真

基于 htsim，研究接收端消费受限时，Leaf Event-driven Trimming 能否限制 PFC 向上游扩散、改善 Victim 通信，并量化受阻通信的裁剪与可靠恢复代价。

## 常规 B3 模型配置

- **网络**：128 NIC、8 Leaf、8 Spine，400 Gbit/s；链路传播 1 μs，额外交换流水线 0 ns。
- **包长**：MTU 4150 B，逻辑头 64 B，最大 Payload 4086 B；末包按实际长度计账。
- **交换机**：每台 20 MiB Buffer，含每物理端口 128 KiB headroom；动态 PFC `XOFF = 8192 B + shared_free / 8`，XOFF–XON 滞回 32 KiB（受 XON 下限约束）。
- **ECN**：常规 DCQCN 配置为 Kmin/Kmax 250/1500 KiB、Pmax=1；真实出队后按剩余数据队列概率标记，保留上游 CE。
- **端侧**：有限 NIC RX 与控制处理资源，真实 host 消费和 PFC；Unordered 接收、16K PSN 追踪、64-bit SACK、选择性重传及 pacing。
- **Hybrid 路由**：当前 A2A 主要使用 OPS、也可用 MP-RDMA 或 REPS，默认 CC 为 `dctcp_variant`，也可用`dcqcn`；背景长短流使用 per-flow ECMP/DCQCN。OPS 为每包随机 entropy 后哈希选路。

## Trimming 方案

Leaf 在完整数据包准入前做决定。固定和自适应出口水线比较预计入队后的 TX 占用。Ingress 根据向该出口供包的入口 PG 深度开启，观察到出口背压结束即撤销裁剪。

裁剪时保留 64 B Header，经控制队列送达接收 NIC，触发 NACK 与选择性重传。已入队的完整包继续按原调度出队。DCTCP-v 对有效 NACK 按被确认缺失的 Payload 字节数降窗，最低为一个 MTU。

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

在仓库根目录执行。需要 Python 3、g++、make；绘图依赖 numpy、pandas、matplotlib、tabulate。较早的专题实验使用本地 `results/` 中的冻结构建和输入。

## 主方案 · 1 μs 快照驱动的动态出口水线

64 NIC、OS1、400 Gbit/s，OPS / DCTCP-v。Leaf 每 1 μs 采集入口 PG 占用、动态 XOFF 和出口 PFC，1 μs 后拿到该批读数。观测到 PAUSE 即在对应出口启用水线 `K = floor(β × 当前剩余 shared buffer)`，观测到恢复即关闭。β 由最近一批入口余量计算，支持连续值及 4 bit 向下量化。

```bash
make -C experiments/pretrim/studies/snapshot_beta -j4
python3 experiments/pretrim/studies/snapshot_beta/replay.py linear-sync8-2qp beta-discrete 200 41
```

实验包括 Strict8（1 QP/对）、Linear-sync16（1 QP/对）、Linear-sync8（2 QP/对），同时保留 No Trim、Egress、Ingress、Ingress-XON 四组对照。[实验参数与 β 推导](experiments/pretrim/studies/snapshot_beta/README.md) · [三种调度对照结果](experiments/pretrim/studies/snapshot_beta/comparison.csv)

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

## DCQCN 默认参数

每 QP 初速 20 Gbps，恢复周期 30 μs，AI/HAI 为 20/50 Mbps。由 CNP 触发降速时，至少保留原速率的 88%。Leaf 和 Spine 的 ECN 水线均为 250/1500 KiB。[完整参数](experiments/pretrim/dcqcn_default_parameters.json)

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

## 独立仿真的裁剪配置

**Ingress** 按 Leaf 出口的数据优先级独立控制。观察到该出口被下游 PFC 暂停后，检查同优先级、且有完整数据包驻留在该出口的入口 PG。任一关联 PG 的占用达到 `max(0, 动态 XOFF − 192 KiB)`，即开启该出口的裁剪。开启后即使 PG 回落，也持续裁剪新到达该出口的完整数据包。**观察到出口解除暂停时立即关闭**。物理 PFC 仍按自身的 XOFF、XON 和 headroom 条件恢复。

| 裁剪方式 | 独立仿真入口 | 决策依据 |
|---|---|---|
| 固定出口水线 | `--trim-threshold 100` | 预计入队后的 TX 占用超过 100 KiB 时裁剪。水线为 0 时，已观察到 PAUSE 的出口裁剪每个新到的完整包。 |
| ρ 出口水线 | `--trim-ingress-rho 0.25` | 识别到暂停时安装 `K = floor[ρ × max(min_margin, 0) / (1 + α)]`，随后逐包比较预计 TX 占用与 K。 |
| Egress 余量水线 | `--trim-tx-margin-kib 192` | 识别到暂停时安装 `K = max(0, min_margin − 192 KiB)`，随后逐包比较预计 TX 占用与 K。 |
| Ingress 门控 | `--trim-ingress-margin-kib 192` | 实时检查关联 PG，达到开启线后保持至观察到该出口恢复。 |

`min_margin` 为同优先级入口 PG 到动态 XOFF 的最小余量。绝对出口水线在同一次观测到的暂停中只安装一次。独立入口缺省采用固定 100 KiB，`--trim-threshold off` 关闭提前裁剪。ASTRA 和 Direct 入口用 `--trim-policy ingress` 选择 Ingress，余量默认 192 KiB。

### PFC 观测时序

裁剪方式与 PFC 检测模型可独立选择。两种模型都读取实时队列和动态 XOFF，额外水线安装时延为零。

- `--trim-execution-model ideal` 为默认值，出口实际暂停和恢复均在事件发生时可见。
- `--trim-execution-model polled` 默认每 2 μs 采样一次，1 μs 后返回样本。持续的状态改变在 1–3 μs 后可见，短于采样间隔的完整暂停可能漏检。Ingress 在首个显示恢复的样本返回时关闭。

## Chakra / ASTRA输入与直接A2A输入

两种入口共用 RDMA 网络模型。`AstraSim_RDMA_HTSim` 接收由 Chakra 和 ASTRA 展开的通信，`Direct_RDMA_HTSim` 在本地生成 A2A。两者均支持 Ingress、出口水线及理想或轮询检测。[输入、调度和参数说明](docs/ASTRA_TRIM_PARITY.md)
