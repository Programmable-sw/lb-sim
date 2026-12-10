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
| 端侧 CC | 可选 DCQCN 、mprdma_cc（类似 LDCP）、UET NSCC。mprdma_cc、NSCC 的初窗均为 1 BDP。DCQCN 每 QP 默认初速为 30 Gbit/s，增速周期为 30 μs。 |
| 可靠传输 | 有限 NIC RX、host 消费、乱序接收、16K PSN 跟踪、64 位 SACK 和选择性重传。无损模式的 RTO 为 2 ms，从源 NIC 实际起发开始计时。 |

## 裁剪水线

`off` 为 No Trim。`smart` 在观测到出口被下游 PFC 暂停时，用同优先级入口 PG 的最小 XOFF 余量扣除 192 KiB，结合出口已有积压选一次系数（1/128 开始的 2 的幂次）。新包预计入队深度超过「系数 × 当前空闲共享池」时裁剪，出口恢复时关闭。PFC 每 1 μs 采样，读取延迟 1 μs。[计算公式](experiments/pretrim/studies/snapshot_beta/PAUSE_ALPHA_MAPPING.md)

裁剪 Header 触发可靠重传。mprdma_cc 每个有效 NACK 减 1 MTU；DCQCN 仅在 QP 选路为 ECMP 时对有效 NACK 执行速率减半，与 CNP 共用 4 µs 降速间隔；NSCC 先判断 Quick Adapt，再按其反馈规则处理窗口。

## 实验与结果

在仓库根目录运行。以下命令使用 seed 41、400 Gbit/s 链路和 100 Gbit/s 的慢 NIC；每个实验把逐方案 JSON 和汇总 `metrics.csv` 写入自己的目录。绘图需要 Python 3 和 Matplotlib。

```bash
study=experiments/pretrim/studies/snapshot_beta
out=experiments/pretrim/results/fixed128-suite-seed41
make -C "$study" -j4
make -C "$study" ndp -j4
```

| 对照方案 | 交换机和端侧行为 |
|---|---|
| `off` · No Trim | ECN、PFC 和端侧可靠恢复；交换机关闭裁剪。随实验选用表中的端侧 CC。 |
| `tail` · Tail trimming | 所有交换机数据出口配置 αₑ=1。新包会使出口 Shared 占用超过准入后的剩余 Shared 时，以裁剪代替尾丢；触发条件与下游 PAUSE 独立。 |
| `fixed` · 固定系数裁剪 | Leaf 检测到下游 PFC 暂停后，预计出口队深超过当前空闲共享池的 1/128 即裁剪。采样、读取延迟及退出条件与自适应方案相同。 |
| `smart` · 事件驱动裁剪 | Leaf 观测到目的 NIC 的 PAUSE 后，按入口余量选出口系数，恢复后撤销。与前两项共用同一 CC、MMU、PFC 和负载。 |
| `ndp` · 原生 NDP | 交换机的数据队列 8 个 MTU，超额裁剪，优先转发包头。接收端收到完整包回 ACK，收到裁剪头回 NACK 请求重传，再用 PULL 告诉源端何时可以继续发包。 |

NDP 单独运行整套传输协议。每张 NIC 为所有入流共享一个 PULL 调度器，按 396 Gbit/s 的节奏发放发送许可；慢 NIC 的 host 仍按实验设定的速率取走数据。接收缓存满时会拒收完整包。NDP 不启用 PFC，所以 Fabric PAUSE 一栏留空，PULL 和拒收次数单列。

### demo1 · 单源 10 QP 的吞吐和队列

NIC0 向 NIC56 同时发起 10 条 3 MiB 长流，固定路径，10 条流共享一个 400 Gbit/s 的源端口。50 µs 起，NIC56 消费从 400 降到 100 Gbit/s，持续至完成。看 NIC 实际消费的有效吞吐、逐 QP FCT 和最后完成时间。运行结果如下。

```bash
for cc in dcqcn mprdma_cc nscc; do
  python3 "$study/compare.py" single10 --cc "$cc" --out "$out"
done
cat "$out/single10/dcqcn/seed41-100G/metrics.csv"
ls "$out"/single10/*/seed41-100G/single10.png
```

图中依次为实际源发送速率、源端总速率设定或总 cwnd、目的 Leaf 的入口 PG 与 XOFF、出口积压与裁剪水线、每 2 µs 的裁剪数、NIC56 的 host 有效吞吐。Tail 的出口比较按 Shared 字节计，图中单列该曲线。

### demo2 · 2 打 1 加健康受害流

NIC0、NIC8 各用 10 条 2 MiB QP 向 NIC56 发送。NIC56 在 50–250 µs 降速。55 µs 时，NIC32 向正常消费的 NIC57 发送一条 2 MiB 流。三股数据都经 Spine0 进入 Leaf7，受害流有自己的目的 NIC，却会遇到同一条上游链路的暂停。比较受害流 FCT、20 条受阻流的平均 FCT、Fabric PAUSE 和重传量。

```bash
for cc in dcqcn mprdma_cc nscc; do
  python3 "$study/compare.py" incast-victim --cc "$cc" --out "$out"
done
cat "$out/incast-victim/dcqcn/seed41-100G/metrics.csv"
```

### 主实验一 · 双组 32 卡 A2A，Strict8

64 卡按奇偶分成两个 32 卡组，每个 Leaf 各有 4 卡属于每组。每个有向对发送 1 MiB，每个源最多同时有 8 条未完成发送，收到一条完整确认即可补下一条。DCQCN 每 QP 初速 30 Gbit/s，每源首批合计 240 Gbit/s。NIC56 自 50 µs 起持续降速。比较含慢 NIC 的组 JCT、健康组 JCT、健康组有效吞吐、Fabric PAUSE、重传 MiB 和 RTO 次数。每组按首条提交到最后一次有效载荷完成 host 消费计时；每组有 32 × 31 个有向 peer 对，每对 peer 之间 1 MiB，两组合计 1984 MiB。健康组有效吞吐为总通信量除以 JCT。

```bash
for cc in dcqcn mprdma_cc nscc; do
  python3 "$study/compare.py" strict8 --cc "$cc" --out "$out"
done
cat "$out/strict8/dcqcn/seed41-100G/metrics.csv"
```

### 主实验二 · 64 卡单组热点 MoE Dispatch

64 张卡组成一个专家并行组。每个源向其余 63 张卡发送，最多同时向 8 个目的端通信，共 4032 条消息，每源 3.875 MiB，总计 248 MiB。63 个远端源合计向热点 NIC56 发送 62 MiB，其余字节均分给普通目的。NIC56 从 50 µs 起按 100 Gbit/s 消费。本场景（`moe64`）的 DCQCN 每 QP 初速为 20 Gbit/s。比较整个 Dispatch 的 CCT、热点收齐时间，以及 63 个普通专家的 P50、P95 和最大收齐时间。

```bash
for cc in dcqcn mprdma_cc nscc; do
  python3 "$study/compare.py" moe64 --cc "$cc" --out "$out"
done
cat "$out/moe64/dcqcn/seed41-100G/metrics.csv"
```

四个入口均支持 `--rate 50|100|200` 和 `--policies`。例如只比较 RDMA 应用事件驱动裁剪前后的结果，可加 `--policies off smart`。Fabric PAUSE 的单位是 link-µs，累计交换机之间各链路的有效暂停时间；最后一跳 NIC 反压单列。

## 旧实验

以下命令从 `experiments/pretrim/` 运行。独立模型使用 `python3 build.py` 构建。历史对照沿用各脚本的负载与 CC 配置。

| 实验 | 启动命令 |
|---|---|
| 混合受害流：双 A2A、长流与周期短流 | `python3 run_regular.py --lb ops --trim-threshold off --seed 41 --output runs/hybrid-notrim --execute`；水线对照用 `python3 run_victim_dequeue_fourway.py` |
| 集合通信调度与规模 | `python3 studies/snapshot_beta/replay.py linear-sync16 off 200 41`；收发各 8 条用 `linear-sync8`，双 QP 用 `linear-sync8-2qp`；16 卡用 `python3 run_a2a16_pair1qp_four_gates.py` |
| Permutation：置换通信与动态水线 | `python3 run_adaptive_permutation.py`、`python3 run_permutation_immediate.py` |
| WebSearch：逐流 ECMP 与 DCQCN | `python3 run_regular.py --workload WebSearch --lb ecmp --load 0.7 --trim-threshold off --output runs/web70-normal --execute` |
| 单源与 incast：速率、窗口及队列 | `python3 run_single_flow_model.py`、`python3 run_single_flow_dcqcn_model.py`；四源汇聚用 `python3 dcqcn_nvidia_incast.py --flow-mib 5 --output runs/incast-4to1` |
| 历史单源 10 QP 曲线 | `python3 run_ten_qp_dctcp_model.py`、`python3 run_ten_qp_dcqcn_model.py` |
| 入口余量、共享缓存与出队 ECN | `python3 run_ingress_margin_rho.py`、`python3 run_dequeue_rho_matrix.py` |
| Headroom 与 XON | `python3 run_headroom_xon_regression.py` |
| 可靠恢复、端侧流控与恢复通知 | `python3 -m unittest discover -s tests -p test_pretrim_fc_network.py`、`python3 -m unittest discover -s tests -p test_event_resume_network.py` |
| 有损交换 | `python3 -m unittest discover -s tests -p test_lossy_switch.py` |

**Chakra / ASTRA 输入。** 设置 `ASTRA_ROOT` 指向已初始化子模块的 ASTRA-Sim 源码，然后运行：

```bash
cmake -S astra_rdma -B .build/astra -DASTRA_ROOT="$ASTRA_ROOT"
cmake --build .build/astra --target AstraSim_RDMA_HTSim -j4
python3 astra_rdma/run_validation.py --astra-root "$ASTRA_ROOT" --case full64 --binary .build/astra/AstraSim_RDMA_HTSim --out runs/astra64
```
