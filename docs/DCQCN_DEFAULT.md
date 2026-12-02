# DCQCN 默认配置（2026-11-30）

|参数|默认值|
|---|---|
|用户入口|`--dcqcn-profile dcqcn`（run_regular.py默认）；底层省略`--dcqcn-model`或指定`--dcqcn-model dcqcn`|
|实际模型|`nvidia-barre`，显式CNP、逐QP pacing|
|Kmin/Kmax（leaf/spine）|250/1500 KiB，256000/1536000 B|
|pmax|100%|
|AI/HAI|20/50 Mbps，0.02/0.05 Gbps|
|增速计时器|30 μs|
|CNP最小间隔|1 μs|
|降速检查|4 μs|
|α逻辑更新周期|1 μs|
|g|1/256|
|α初值|1（精确值）|
|FAST阈值|1|
|字节恢复门限|2097088 B = 32767×64，按实际发送wire bytes计数|
|单次降速保留比例|至少88%，最大降幅12%|
|降速系数|RPG_GD=11，乘数max(1−α/2,0.88)|
|QP初速|20 Gbps；可由显式参数或逐流初速覆盖|
|最低速率|1 Mbps|
|首次CNP特殊立即降速|关闭，进入普通反馈流程|
|clamp_target|关闭|
|ECN范围|所有交换机出口，包括源leaf和末跳|

`run_regular.py` 默认使用 `--dcqcn-profile dcqcn`。直接运行仿真器时，`--cc dcqcn --dcqcn-model dcqcn` 选择同一套参数，显式传入的参数可覆盖默认值。[机器可读参数](../experiments/pretrim/dcqcn_default_parameters.json) · [CLI 参数生成器](../experiments/pretrim/dcqcn_default_profile.py)

首次 CNP 启动 α 时钟。每个 1 μs 周期记录是否收到过 CNP，在后续控制事件到达时结算 α。降速检查间隔为 4 μs。有效的裁剪 NACK 可以使速率减半，NACK 与 CNP 共用降速间隔。

纯 DCTCP-v 实验按 0.2/0.8 BDP 设置 ECN 水线，按整包向上取整。当前链路的 BDP 为 416856 B，MTU 为 4150 B，得到 Kmin/Kmax 为 87150/336150 B，Pmax 为 1。混合 B3 负载使用表中的 DCQCN 水线。
