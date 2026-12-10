# 主实验入口

[实验说明及运行命令](../../../../README.md#实验与结果)。`compare.py` 对同一负载运行 No Trim、完整 NDP、Tail trimming、PFC 触发的固定 1/128 和自适应水线，生成 `metrics.csv` 与逐方案 JSON。`single10` 和 `incast-victim` 使用固定 Spine0；`strict8` 和 `moe64` 的数据使用 OPS。单独运行 RDMA 方案用 `replay.py`，原生 NDP 用 `replay_ndp.py`。

## 水线如何计算

Leaf 每 1 μs 同时采样入口 PG 占用、动态 XOFF、共享空闲量和出口 PFC 状态，读数在 1 μs 后可见。主实验用 `smart`。每个出口首次观测到 PAUSE 时，取同一快照的出口队深 Q₀ 和最小入口余量 h。额外准入预算 b=floor(16·max(h−192 KiB,0)/17)。从 1/2 至 1/128 的七个二次幂档中选择不超过 (Q₀+b)/可用池总容量的最大系数。预算不足时用 1/128 并计数。同一次暂停沿用这个系数，每个完整包到达时只比较预计出口深度与 `floor(α_e × 实时空闲共享缓存)`。观测到恢复即关闭。

其他水线入口保留 `tx-margin`、`ingress`、`ingress-xon`、`beta-continuous` 和 `beta-discrete`。集合通信历史调度可选 `linear-sync8`、`linear-sync16`（每对一个 QP）和 `linear-sync8-2qp`（每对两个 QP）。
