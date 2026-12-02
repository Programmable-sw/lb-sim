# Trimming与Chakra/ASTRA双输入

本模块复用 `experiments/pretrim/src` 的完整网络模型；不替换CC、NIC RX/消费、MMU、真实PFC、ACK/SACK/NACK和选择性恢复。原独立仿真入口仍保留。

## 输入与调度

- `AstraSim_RDMA_HTSim`：Chakra ET经过原生ASTRA展开；默认 `--message-scheduling native` 保留Direct8接收驱动推进。
- `--message-scheduling strict8`：在ASTRA提交与RDMA创建之间增加每源FIFO门控，完整发送ACK后补位，至多8条ACK未完成消息。`astra_request`与真正启动的`astra_submit`分开记录。接收回调不提前生成。
- `Direct_RDMA_HTSim`：不依赖ASTRA运行时的合成全局A2A入口，`--ranks 64 --pair-bytes 1048576`。native采用循环目的序列、初始8条、接收完成推进；strict8由ACK完成推进。这个入口复刻调度规则，不承诺复刻ASTRA全部本地资源/事件顺序。每条消息启动前10ns本地延迟，单独标注，不能用其结果冒充ASTRA结果。

## 裁剪配置

两个入口均通过 `--trim-policy` 选择策略。1 μs 主方案的参数和三种调度见[快照水线实验](../experiments/pretrim/studies/snapshot_beta/README.md)。

| 策略 | 开启与退出 |
|---|---|
| `off` | 关闭事件驱动裁剪。 |
| `fixed` | 用 `--trim-threshold 100` 设置固定出口水线，单位 KiB。预计入队后的 TX 占用超过水线即裁剪。 |
| `rho` | 观察到暂停时安装 `K = floor(max(0,min_margin) × ρ / (1+α))`，参数为 `--trim-ingress-rho`。 |
| `tx-margin` | 观察到暂停时安装 `K = max(0,min_margin − a)`，可用 `--trim-ingress-margin-kib` 指定 a。 |
| `ingress-xon` | 进入条件与 Ingress 相同。仅在关联 PG 最大占用严格低于开启线减 32 KiB（最低 0）时退出。 |
| `beta-continuous`、`beta-discrete` | 在 `polled` 模式下按快照更新连续或 4 bit β，暂停时逐包按实时剩余共享池计算出口水线。 |
| `ingress` | 观察到该出口已暂停且任一关联入口 PG 达到 `max(0,XOFF − a)` 时开启。默认 a 为 192 KiB。开启后保持至观察到该出口恢复。 |

`min_margin` 为同优先级入口到动态 XOFF 的最小余量。Ingress 仅监测有完整数据包驻留在该出口的关联 PG，门控对发往该出口的新完整包生效。固定与自适应出口水线按预计 TX 占用比较。`--trim-execution-model ideal` 即时观察 PFC 状态。`polled` 默认每 2 μs 采样、1 μs 后返回。快照 β 专题将轮询周期设为 1 μs。

## 适配范围

适配器仍冻结64 NIC OS1、alpha_ingress=1/16、通用前端默认 seed41（快照实验入口可选 41/42）、OPS/ECMP/REPS/MP-RDMA选择及DCTCP-v。这不是所有旧实验CLI的通用透传；需要其他CC/拓扑时必须另行接线验证。完整源模型仍在目录中、独立入口可用，不能因此宣称ASTRA入口已经暴露所有历史配置。

该适配器沿用同 Leaf 通信经 Spine 的历史拓扑处理。

## 验证口径

调度验收核对每源实际提交数与 ACK 完成数。裁剪验收核对入口 PG 的触发条件、出口恢复时的门控状态、完整消息交付、缓存守恒及最终排空。JCT 与 Fabric PAUSE 分别统计。
