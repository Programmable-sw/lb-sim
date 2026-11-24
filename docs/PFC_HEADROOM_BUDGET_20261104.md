> 2026-11-08：本报告引用的旧实验数据已按用户要求清理，历史图表/数据链接不再可用。最新统一60G初速实验见 `experiments/pretrim/results/dcqcn-init60-seeds-20261108/`。本文件仅保留历史文字记录。

# 400G / 1μs链路的PFC headroom预算

## 冻结选择与范围

采用128KiB/物理端口作为当前默认值，仍从20MiB物理总缓存中扣除。
旧96KiB构建和 `results/victim-ppt-current-20261104` 全部保留。
新18点单独存放于 `experiments/pretrim/results/victim-ppt-current-h128-20261104`。
不修改CC、ECN参数、负载、裁剪水线、NIC RX或PFC调度语义。

## 代码时序及预算

`main.cpp::check_switch_mmu`在准入更新后检查动态XOFF，立即调用
`send_switch_pfc`。PFC使用64B控制帧，经当前FIFO控制队列和共享物理serializer传输。
`PFC_TX`表示生成/提交，不是物理tx_start；`PFC_RX`才切换上游真实数据发送门控。
已开始序列化的完整包不可撤销。当前交换额外流水线为0，单向传播1μs。

每个当前lossless ingress PG对应一条400G物理入口，速率为50000B/μs。
不把8条入口总速率计入单PG，也不使用端到端8.33712μs的BDP作为headroom。

预算按不依赖下游出队释放空间的保守方式计算：

| 项目 | 字节预算 |
|---|---:|
| 反向PFC与正向最后数据的两次传播 | 100000 |
| 反向端口正在发送的不可抢占满包 | 4150 |
| 上游收到PAUSE时正在发送的满包 | 4150 |
| 完整包计数/事件边界额外安全包 | 4150 |
| PFC序列化 | 64 |
| 合计（不含额外FIFO控制排队） | 112514 |
| 128KiB剩余量 | 18558 |

剩余量允许额外FIFO控制队列等待约0.37116μs。该模型按实际字节记账，
没有额外cell取整；第三个MTU是保守安全余量，不表示存在额外物理缓存。
反向当前包和上游当前包是两个不同serializer，不重复计算同一个物理缓存。

从真实同一端口FIFO的PFC_TX/PFC_RX逐帧配对得到：

`W_total = max(0, t_RX - t_generated - 1μs - 64/50000 μs)`

`H_required = 112514 + 50000 * max(0, W_total - 4150/50000)`

W_total含反向端口当前包剩余序列化，因此减去已预算的最多一个MTU等待，
仅把超出部分再次计入。实验检查全部PFC送达、预算不超过131072B、
headroom无违规和准入无丢弃；并报告实际最大PG headroom使用量。

## 不是任意负载下的绝对保证

PFC并无独立于所有控制包的最高级专队列，控制缓存最多256KiB；若这部分
全挤在PFC前面，128KiB无法保证。以整个256KiB控制预算再保守加到上表，
可得到374658B，约需384KiB headroom；但这会显著削减数据Shared，
且仍不能防止控制帧丢失或无限反压。因此本次不盲目按极端控制队列占满扩大预留，
选128KiB并明确验证当前负载的实际控制延迟。若条件不成立，停止，不事后调参。

## 物理划分影响

|交换机|端口数|96KiB下Shared|128KiB下Shared|相同Shared使用量时XOFF降低|
|---|---:|---:|---:|---:|
|Leaf|24|17728KiB|16960KiB|96KiB|
|Spine|8|19392KiB|19136KiB|32KiB|

公式：Shared=20MiB-256KiB控制预留-端口数×8KiB reserve-端口数×headroom。
headroom变大既改善停发在途保护，也使动态XOFF可能更早触发，不能把新旧差异全归于CC。

## 执行计划与验证

- [x] 默认128KiB测试先在旧构建失败（98304 != 131072）。
- [x] 将默认值改为128KiB，保留命令行覆盖能力和旧结果。
- [x] 构建并运行headroom、网络时序专项测试（1+2项通过）。
- [x] 冻结新构建、源码、原流量哈希；先运行3 LB的200μs B0，再运行200μs S100。
- [x] 通过后完成100/50μs；每批最多3点，失败不启动后续批次。
- [x] 输出旧PPT/当前六项绝对指标、各自B0/S100配对变化和资源审计。

复现：`python3 experiments/pretrim/build.py --jobs 2`；
`python3 experiments/pretrim/replay_ppt_current.py`。

## 18点实测验收

OPS、REPS、MP-RDMA × 50/100/200μs × B0/S100，全部seed41。
全部唯一可靠交付、物理守恒、最终排空；零headroom违规、零准入丢弃、
零RTO、零metadata拒收。各点PFC逐帧匹配完整。

- 最大PG headroom使用104134B，比旧96KiB多5830B，比128KiB少26938B。
- 最大PFC控制等待0.08284μs（含反向正在序列化的包），低于一个MTU的0.083μs。
- 按上述公式计算的最大保守需求112514B，仍有18558B余量。
- 这证明128KiB适用于本轮18点，不是任意控制拥塞下的无损保证。
- 与上一96KiB复跑源码快照比较，唯一生产代码差异为headroom默认值及说明注释。

构建SHA-256：`84dc8337c0244021c8717adfb30f37dbb07152a4bfb2f1f81eb1b58fed6bc040`。
原业务输入SHA-256：`34c6111ba501caf041957d00288119be35ace321a85d872f85a7d5af98a4cf81`。

结果目录：`experiments/pretrim/results/victim-ppt-current-h128-20261104/`。
`COMPARISON.md`提供18点六项完成时间；`OLD_VS_CURRENT.csv`提供旧PPT/当前绝对值；
`PAIRED_COMPARISON.csv`分别计算各版本内部B0/S100收益。
每点的`HEADROOM_AUDIT.json`及`PFC_REACTION_BUDGET.csv`保留预算验证证据。

200μs下，新版S100相对新版B0：健康A2A-B改善66.55%–66.90%，
Blocked-long改善6.57%–9.88%，Fabric PAUSE减少82.67%–83.46%。
但50μs下Blocked-long仍退化约2.75%–3.92%，不能宣称所有业务均获益。
新版Blocked-long绝对FCT高于旧PPT；CC、ECN、时延、MTU、metadata和headroom
同时存在版本差异，不能以本复跑单独归因于DCQCN或headroom。

## 2026-11-10 当前代码复核及incast压力检查

旧18点数据已清理，不用历史文字替代当前验证。当前默认headroom仍128KiB，400Gbps、单向1us、MTU4150B。

首次XOFF之前，n个入口贡献同一出口，Q上界为n×8KiB+nS/(n+8)，包含reserve，忽略包级越界。20MiB/24端口Leaf的S=16960KiB；n=24时Q<12912KiB（12.609375MiB），仍小于S。目标NIC当前路由只有8个spine ingress，n=8时上界8544KiB。即使同leaf流量也经spine，无23/24入口直接同egress路径。

新增压力检查：23个sender，每流8MiB，初速400G，receiver112在50–250us停消费，预裁剪关闭，ECN水线高于缓存；seed41，观测到5000us。8条Spine入口向leaf7-nic112汇聚；同leaf源额外制造源leaf排队和控制竞争。

结果：最大单PG headroom107900B，距131072B尚余23172B；8203次headroom分配，28850个XOFF帧逐帧匹配，最大生成至上游接收延迟1.08416us。无headroom违规、准入丢弃、MMU违规，所有流可靠交付并排空。含4150B反向当前帧等待的保守预算112514B，额外控制排队上界约0.37116us；此次等待小于一满包时间。

仍非任意控制拥塞下保证：PFC与ACK等共享FIFO控制队列，256KiB控制队列可带来超过128KiB余量的停发延迟，且控制满会drop。未改代码。

既有test_pfc_headroom.py此次失败在“headroom_allocations>0”：当前默认CC下短WebSearch未触发headroom分配；此前容量、run_valid、drain断言通过。这是该测试未覆盖预期压力，不能报告测试全通过，也不等于headroom不足。新增定向压力检查补足当前问题的验证。

证据：[AUDIT.json](../experiments/pretrim/results/mmu-incast-audit-20261110/AUDIT.json)、同目录RUN.json/TRAFFIC.csv/trace.jsonl。
