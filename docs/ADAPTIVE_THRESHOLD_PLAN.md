# 自适应出口水线：冻结实现与评估

用户批准：仅实现公式，不建立SCOP框架。固定S100保留。

- 算法：rho=gamma/(8+gamma)，K=floor(rho*(MMU shared_free+egress data bytes))。
- q为现有完整数据队列内存占用；F严格取MMU真实Shared余量，Reserve/Headroom不重复扣除。此映射并非原公式全共享假设，必须报告。
- 轮询2us，快照到写回1us。初始化禁用，非PAUSE出口禁用；数据面仍检查真实PAUSE，不因陈旧快照裁剪已恢复出口。
- 不增加实时Ingress guard，不修改CC/NACK/调度，不使用已知故障恢复时间。
- 参数：--trim-adaptive-gamma（正数启用），--trim-poll-us，--trim-writeback-us；固定水线命令不变。
- 日志记录采样/安装时刻、F、q、K、最小Ingress margin。字节精度向下取整，当前模型无cell舍入，不能声称模拟硬件cell。

执行顺序：单元测试→禁用时回归→小规模真实网络测试→OPS扫描→固定候选跨LB。
OPS先原纯A2A：NIC112/113从50us开始消费降至300/200/100/0G，持续100/200/400us；B0/S100/gamma0.25/0.5/1/2，seed41共72点。
另保留纯Permutation的无扩散负面对照，不把筛选数据作为独立统计证据。
推荐条件优先保持健康A2A-B隔离、减少受阻QP成本与重复恢复；不能仅以Trim或XOFF最少选gamma。如无稳健候选，报告反例，不自动新增算法。

检查：测试公式单调性/禁用/延迟；所有点验证唯一交付、资源守恒、排空。新的二进制和源码快照独立保存，旧结果不覆盖。
