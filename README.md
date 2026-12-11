# PFC 扩散与事件驱动裁剪仿真

当接收 NIC 的 host 消费变慢，NIC 会用 PFC 暂停最后一跳。如果目的 Leaf 的入口也开始反压 Spine，会出现 HoL Blocking 现象产生 Victim flow。本 htsim 项目研究 Leaf 通过裁剪发往慢 NIC 的新包来保护健康通信的效果，以及观测受阻流代价和网络控制开销。

## 模型配置

| 项目 | 配置 |
|---|---|
| 拓扑 | 混合流量实验用 128 NIC、8 Leaf、8 Spine。双组集合通信用 64 NIC、8 Leaf、8 Spine，每 Leaf 8 卡，1:1 无超售。链路均为 400 Gbit/s，传播时延 1 μs，额外交换流水线时延 0 ns。 |
| 包与缓存 | MTU 4150 B，头部 64 B，每包最多 4086 B Payload，末包按实际长度计。每台交换机 20 MiB 缓存，每物理端口预留 128 KiB headroom。 |
| 动态 PFC | 入口优先级组（PG）的 XOFF 为 8192 B 加上剩余共享缓存乘以入口系数。仿真默认用 1/16。XON 比 XOFF 低 32 KiB。 |
| ECN 标记 | Leaf 和 Spine 在数据包出队后按剩余队列深度做概率标记，保留上游 CE。主实验的 Pmax 为 1。 |
| 主实验选路与 ECN | 32+32 A2A 默认 OPS 逐包喷洒；单源 10 QP 的数据、重传和反馈共用 Spine0。三种 CC 共用跨 Leaf 的出队 ECN 水线，Kmin/Kmax 为 87,150/336,150 B（约 0.2/0.8 BDP），Pmax 为 1。 |
| 端侧 CC | 可选 DCQCN、mprdma_cc（类似 LDCP）、UET NSCC。mprdma_cc、NSCC 的初窗均为 1 BDP。DCQCN 每 QP 默认初速为 30 Gbit/s，增速周期为 30 μs。 |
| 可靠传输 | 有限 NIC RX、host 消费、乱序接收、16K PSN 跟踪、64 位 SACK 和选择性重传。无损模式的 RTO 为 2 ms，从源 NIC 实际起发开始计时。 |

## 裁剪水线

`off` 为 No Trim。`smart` 在观测到出口被下游 PFC 暂停时，用同优先级入口 PG 的最小 XOFF 余量扣除 192 KiB，结合出口已有积压选一次系数（1/128 开始的 2 的幂次）。新包预计入队深度超过「系数 × 当前空闲共享池」时裁剪，出口恢复时关闭。PFC 每 1 μs 采样，读取延迟 1 μs。[计算公式](experiments/pretrim/studies/snapshot_beta/PAUSE_ALPHA_MAPPING.md)

裁剪 Header 触发可靠重传。mprdma_cc 每个有效 NACK 减 1 MTU；DCQCN 仅在 QP 选路为 ECMP 时对有效 NACK 执行速率减半，与 CNP 共用 4 µs 降速间隔；NSCC 先判断 Quick Adapt，再按其反馈规则处理窗口。

## 实验与结果

首次构建（绘图依赖 Matplotlib）：

```bash
make -C experiments/pretrim/studies/snapshot_beta -j4 all ndp
```

实验配置与启动入口：[run.sh](run.sh)（`./run.sh`）。`RATES=(50 100 200)` 一次跑三档，单档写作 `RATES=(100)`。

**输出目录**　`experiments/pretrim/results/local/<实验名>/`。多档合并输出一张对比图和一份完整指标表，文件名为 `rate_sweep_*.png` 和 `rate_sweep_*.csv`。

| 对照方案 | 交换机和端侧行为 |
|---|---|
| `off` · No Trim | ECN、PFC 和端侧可靠恢复；交换机关闭裁剪。随实验选用表中的端侧 CC。 |
| `tail` · Tail trimming | 所有交换机数据出口配置 αₑ=1。新包会使出口 Shared 占用超过准入后的剩余 Shared 时，以裁剪代替尾丢；触发条件与下游 PAUSE 独立。 |
| `fixed` · 固定系数裁剪 | Leaf 检测到下游 PFC 暂停后，预计出口队深超过当前空闲共享池的 1/128 即裁剪。采样、读取延迟及退出条件与自适应方案相同。 |
| `smart` · 事件驱动裁剪 | Leaf 观测到目的 NIC 的 PAUSE 后，按入口余量选出口系数，恢复后撤销。与前两项共用同一 CC、MMU、PFC 和负载。 |
| `smart1` · 绝对出口水线 | 识别到 PAUSE 时安装 T = margin，持续到观测到恢复。已有出口积压计入与 T 比较的预计队深。 |
| `smart2` · 相对出口水线 | 识别到 PAUSE 时将 margin/F₀ 向下映射到 1/2 至 1/128 的离散系数，之后 T = α × 当前剩余池。F₀ 为同批采样的剩余池，最低档饱和为 1/128。 |
| `smart3` · 入口占用边界 | 出口 PAUSE 且同优先级最大 PG 占用超过 ¾ × XOFF 时，启用 T = 当前剩余池/128。观察到出口恢复或最大 PG 降至触发线减 32 KiB 时关闭。 |
| `ndp` · 原生 NDP | 交换机的数据队列 8 个 MTU，超额裁剪，优先转发包头。接收端收到完整包回 ACK，收到裁剪头回 NACK 请求重传，再用 PULL 告诉源端何时可以继续发包。 |

smart1–3 使用 1 μs 轮询和 1 μs 读回。smart2 的寄存器每满 256 B 计一格，PG、出口深度和空闲池按整格读取；smart1 和 smart3 的读数按 256 B 向上取整，计算出的水线向下取整到整格。margin = max(0, XOFF − 同优先级最大 PG 占用)，预计出口深度严格超过 T 才裁剪。

NDP 单独运行整套传输协议。每张 NIC 为所有入流共享一个 PULL 调度器，按 396 Gbit/s 的节奏发放发送许可；慢 NIC 的 host 仍按实验设定的速率取走数据。接收缓存满时会拒收完整包。NDP 不启用 PFC，所以 Fabric PAUSE 一栏留空，PULL 和拒收次数单列。

### demo1 · 单源 10 QP 的吞吐和队列

NIC0 向 NIC56 同时发起 10 条 3 MiB 长流，固定路径，10 条流共享一个 400 Gbit/s 的源端口。50 µs 起，NIC56 消费从 400 降到 100 Gbit/s，持续至完成。指标为 NIC 实际消费的有效吞吐、逐 QP FCT 和最后完成时间。

图中依次为实际源发送速率、源端总速率设定或总 cwnd、目的 Leaf 的入口 PG 与 XOFF、出口积压与裁剪水线、每 2 µs 的裁剪数、NIC56 的 host 有效吞吐。Tail 的出口比较按 Shared 字节计，图中单列该曲线。

### demo2 · 2 打 1 加健康受害流

NIC0、NIC8 各用 10 条 2 MiB QP 向 NIC56 发送。NIC56 在 50–250 µs 降速。55 µs 时，NIC32 向正常消费的 NIC57 发送一条 2 MiB 流。三股数据都经 Spine0 进入 Leaf7，受害流有自己的目的 NIC，却会遇到同一条上游链路的暂停。比较受害流 FCT、20 条受阻流的平均 FCT、Fabric PAUSE 和重传量。

### 主实验一 · AB-A2A

64 卡按奇偶分成两个 32 卡组，每个 Leaf 各有 4 卡属于每组。每个有向对发送 1 MiB，每个源最多同时有 8 条未完成发送，收到一条完整确认即可补下一条。DCQCN 每 QP 初速 30 Gbit/s，每源首批合计 240 Gbit/s。NIC56 自 50 µs 起持续降速。比较含慢 NIC 的组 JCT、健康组 JCT、健康组有效吞吐、Fabric PAUSE、重传 MiB 和 RTO 次数。每组按首条提交到最后一次有效载荷完成 host 消费计时；每组有 32 × 31 个有向 peer 对，每对 peer 之间 1 MiB，两组合计 1984 MiB。健康组有效吞吐用该组的 992 MiB 除以该组 JCT。

### 主实验二 · MoE-A2A

64 张卡组成一个专家并行组。每个源向其余 63 张卡发送，最多同时向 8 个目的端通信，共 4032 条消息，每源 3.875 MiB，总计 248 MiB。63 个远端源合计向热点 NIC56 发送 62 MiB，其余字节均分给普通目的。NIC56 从 50 µs 起按 100 Gbit/s 消费。本场景的 DCQCN 每 QP 初速为 20 Gbit/s。比较整个 Dispatch 的 CCT、热点收齐时间，以及 63 个普通专家的 P50、P95 和最大收齐时间。

Fabric PAUSE 的单位是 link-µs，累计交换机之间各链路的有效暂停时间；最后一跳 NIC 反压单列。

## 旧实验

从仓库根目录进入旧实验目录并构建一次。下列命令均在此目录执行。

```bash
cd experiments/pretrim
python3 build.py
```

| 实验 | 运行命令 | 输出 |
|---|---|---|
| 混合受害流（双 A2A、长流、周期短流），OPS，No Trim | `python3 run_regular.py --lb ops --trim-threshold off --output runs/hybrid-notrim --execute` | `runs/hybrid-notrim/RESULT.json` |
| WebSearch，70% 负载，逐流 ECMP、DCQCN，NIC 正常消费 | `python3 run_regular.py --workload WebSearch --lb ecmp --load 0.7 --trim-threshold off --output runs/web70-normal --execute` | `runs/web70-normal/RESULT.json` |
| 四源打一，每源 1 条 5 MiB 流，比较两种 DCQCN 实现 | `python3 dcqcn_nvidia_incast.py --flow-mib 5 --output runs/incast-4to1` | `runs/incast-4to1/{mlx,nvidia-barre}/trace.jsonl.gz` |

混合受害流与 WebSearch 默认 seed 41。对比固定 100 KiB 水线时，将 `--trim-threshold off` 改为 `--trim-threshold 100`，并换一个输出目录。`run_regular.py` 加 `--execute` 才会运行仿真。

**双组 A2A 调度对照**使用独立构建。以下命令运行 Linear-Sync16、No Trim、慢 NIC 消费 200 Gbit/s，并保存指标。第一项也可换成 `linear-sync8` 或 `linear-sync8-2qp`。

```bash
make -C studies/snapshot_beta -j4 all
mkdir -p runs
python3 studies/snapshot_beta/replay.py linear-sync16 off 200 41 > runs/linear-sync16-off-200.json
```
