# 慢接收端下的五方案对照

首轮沿用 64 NIC、32+32 Strict8、每对 1 MiB、每源 8 个发送槽、每 Leaf 每组 4 卡。NIC56 从 50 μs 起降到 200、100 或 50 Gbps，持续到完成。固定 400 Gbps 物理链路、RX/DMA、QP 映射和 seed 41、42。各方案都按唯一 Payload 完成 host 消费计时。

|方案|实验定义|
|---|---|
|No Trim|DCQCN + PFC。保留可靠传输与 ECN，关闭交换机裁剪。|
|NDP|完整 NDP 协议对照，包含浅数据队列裁剪、高优先级 Header 和接收端 PULL。慢 NIC 的 host 消费按同一曲线执行，记录 PULL 的定速依据。|
|UEC trimming|按 UEC v1.0.2 说明实现裁剪和 DSCP_TRIMMED 转发；在运行前固定队列触发条件、阈值、端侧反馈与恢复，并记录采用的传输 profile。单独复用交换机行为时称为 UEC-style trimming。|
|固定系数|首版取 β=1/16，K=floor(β × 实时空闲共享缓存)。与当前系数使用相同的暂停使能、读取延迟、DCQCN、NACK 和恢复路径。|
|当前水线|承接上一轮 Beta。β=max(0,最小 PG 余量−192 KiB)/[(1+1/16)×采样空闲量]，空闲为零时取零。每 1 μs 扫描，1 μs 读取延迟；已观察到暂停时按 K=floor(β × 实时空闲共享缓存) 裁剪，观察到恢复时关闭。|

固定系数与当前系数采用相同 OPS 路由及端侧，No Trim 共享其路由。NDP、UEC 的原生 CC、PFC 与反馈约定须逐项列出，协议级比较用健康组和受阻组 JCT、发往 NIC56 的 FCT、有效吞吐和重传量。对未启用 Fabric PFC 的协议，PAUSE 指标标为不适用。

[已封存的两种门控](archive/strict8-gates-192k/README.md)采用 mprdma_cc。五组在新条件下的实测数据待生成。

[NDP 原论文](https://doi.org/10.1145/3098822.3098825) · [UEC v1.0.2 规范](https://ultraethernet.org/wp-content/uploads/sites/20/2026/01/UE-Specification-1.0.2-1.pdf)
