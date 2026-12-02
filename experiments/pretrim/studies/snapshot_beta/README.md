# 1 μs 快照驱动的出口裁剪

两组 32 个 NIC 按奇偶编号做 all-to-all，每个有向源目的对传 1 MiB，共 1984 MiB。OS1 拓扑使用 8 Leaf、8 Spine、400 Gbit/s 链路和 20 MiB 交换机缓存。NIC56 属于偶数组，从 50 μs 起将 host 消费降至 200、100 或 50 Gbit/s，直到通信完成。两组均使用 OPS / DCTCP-v，初始窗口 1 BDP，ECN 水线为 87150/336150 B。相同种子下各策略共用每对 QP 的 OPS 随机流。

| 调度参数 | 每对 QP | 下一次提交 |
|---|---:|---|
| `strict8` | 1 | 每源最多 8 个发送，发送完成（ACK）后补发。 |
| `linear-sync16` | 1 | 每个 rank 分别挂 16 个发送和 16 个接收。源和目的都挂好后，延迟 10 ns 提交。 |
| `linear-sync8-2qp` | 2 | 每侧挂 8 个逻辑消息，每对同时提交两个 512 KiB QP。两条 QP 均确认后源补挂，两条均交付后目的补挂。 |

## β 水线与对照

Leaf 每 1 μs 采样一次，1 μs 后交付占用快照和每个 NIC 出口的 PFC 状态。仿真按同周期并行读取寄存器建模。连续两个采样点之间的短暂停可能漏检。

- `beta-continuous` 使用本 Leaf 数据优先级的最大入口占用 `X = maxᵢ Xᵢ`。设提前量 `H = 192 KiB`，`U = max(0, XOFF − X − H)`。由于 `XOFF = 8192 + floor(F/16)`，可用共享池的保守上界为 `F_hi = 16 × (XOFF − 8192) + 15`。取 `β = 16U / (17 F_hi)`，使采样时的出口水线至多为 `U / (1 + 1/16)`。收到 PAUSE 样本即开启，随后每批更新 β。每个新到完整包按准入时的剩余共享池计算 `K = floor(β × F_live)`，预计出口占用严格大于 K 时裁剪。收到恢复样本即关闭。
- `beta-discrete` 使用 `j = floor(256β)`、`βq = j/256`。量化向下取整。按半个提前量（96 KiB）作为一档的误差预算，最大共享池 17.625 MiB 下，1/128 一档为 141 KiB，1/256 一档为 70.5 KiB。4 bit 可编码 0–15。当前参数下，最大 β 出现在空 PG、最大共享池处，`256β ≤ 12.603`，故 j 的可达范围为 **0–12**。
- `off` 关闭提前裁剪。`tx-margin`（Egress）在首次观测到暂停时按当时的余量 U 安装固定字节水线。`ingress` 在观测到暂停且向该出口供包的 PG 达到 `C = max(0, XOFF − H)` 时开启，收到恢复样本即关闭。`ingress-xon` 的开启条件相同，开启后仅在关联 PG 最大占用严格小于 `max(0, C − 32 KiB)` 时关闭。两种 Ingress 对照使用实时 PG。

## 回放与结果

在仓库根目录执行，依赖 Python 3、make、支持 C++17 的 g++。回放命令依次接受调度、策略、NIC56 消费速率和种子（41 或 42）。它运行完整仿真，核对可靠交付、排空、快照时序及逐种子指标，遇到差异会返回非零状态。

```bash
make -C experiments/pretrim/studies/snapshot_beta -j4
python3 experiments/pretrim/studies/snapshot_beta/replay.py linear-sync8-2qp beta-discrete 200 41
```

[逐种子结果](per_seed.csv) 含 108 个实验点，[调度对照](comparison.csv) 按两个种子取均值。`healthy_us` 和 `blocked_us` 分别是奇数组和偶数组的 JCT，`fabric_link_us` 为交换机间链路累计 PFC 暂停时间。`victim_pair_p99_us` 统计从其他 Leaf 发往 Leaf7 的 112 条健康逻辑消息，每条消息以最后一个 QP 的 host 交付为准。

以两个种子的均值比较离散 β 和 No Trim，在 NIC56 消费 200 Gbit/s 时，Linear-sync8（2 QP/对）的健康组 JCT 缩短 19.58%，总 JCT 增加 1.05%。同速率下，Linear-sync16 的健康组 JCT 缩短 0.33%，总 JCT 增加 16.59%。
