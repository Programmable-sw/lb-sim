# 默认网络时延与 BDP 迁移

## 当前补充：REPS探索预算使用完整MTU

2026-11-04：REPS初始化及基础RTT更新时的探索预算改为
`floor(BDP / 4150)`，当前为100包，替代此前按4086B Payload计算的102包。
BDP字节数416856B、50包初始cwnd、CC字节记账及FC的101包恢复预算保持不变。
以下迁移过程及历史结果保留原口径。

用户指定：每链路1000 ns、额外交换处理0 ns。保留400 Gbit/s、20 MiB交换机buffer及既有ECN/PFC算法。

实施与验证：

- [x] 以统一 `network_timing.h` 表达链路/交换机时延和跨Leaf网络RTT，覆盖真实数据路径和配置输出。
- [x] 跨Leaf往返8条链路、6次交换处理：网络RTT=8 us（不包含序列化、排队和NIC服务）。
  BDP=400,000 B；REPS按4096 B逻辑包向下取整为97包，FC按4230 B wire向上取整为95包。
- [x] OPS/MP-RDMA/REPS的artifact CC共用8 us初始基准；NSCC初始BDP=400,000 B、maxwnd=600,000 B。
  MP-RDMA初始SRTT同步为8 us；原FC/FastResume/ExtraProbe/EventResume/Batched的FC域共用8 us初值。
- [x] 固定窗口50/128包、NSCC参考标定常量/6 us目标排队/12 us调整周期、E1固定12 us稳定窗口、
  Batched固定4 us槽/16 us周期、1 ms RTO和74次ExtraProbe预算并非当前网络BDP派生量，保持原定义。
- [x] 先运行失败测试，再实现；核验三种LB及DCTCP/NSCC真实路径、初始状态、完整交付和排空。
- [x] 删除本会话生成的四组ECN/incast运行目录、对应脚本/观测器/测试、四份报告/计划和两张图；
  保留其他实验数据及冻结构建，历史结果仍对应旧时延，不能与新构建直接混合。
- [x] 更新时延敏感的固定fixture并审阅变化；运行完整现有测试，更新当前源码/构建身份。

初始网络RTT是明确的网络时延预算；实际包RTT还包含数据/ACK序列化、NIC处理及排队。
沿用现有各算法的最小RTT/平滑RTT更新规则，不用测量到的拥塞RTT重新放大初始BDP。

清理记录：删除上述4组ECN/incast运行及专用脚本、观测器、测试、报告/图；释放 390660809 B。其他runs目录未清理。

最终验证：完整 unittest 回归39项通过（70.393 s）；统一时延及六种LB/CC组合初始化检查通过。

## 2026-11-02：按 REPS 口径补齐序列化

用户确认只对齐 RTT/BDP 计算口径，保留两层拓扑、400 Gbit/s、4230 B wire 数据包、4096 B payload 和 64 B ACK。上文 8 us/400000 B 是此次修改之前的配置记录。

当前统一初始 RTT = 2 × 4 × 1000 ns + 4 × (4230 + 64) × 8 / 400 Gbit/s = 8.34352 us。
BDP = 417176 B；REPS payload 预算 floor(417176/4096) = 101 包；FC wire 预算 ceil(417176/4230) = 99 包；NSCC maxwnd = 625764 B。

沿用当前实际四跳路由（同 Leaf 通信也经过 Spine），不引入源宿近路。统一基准同步到 artifact CC、初始 SRTT 及 FC fallback；物理链路仍仅添加传播与既有真实序列化，避免重复计时。固定窗口、独立算法定时器和历史实验结果保持原定义。

本次验证：构建通过；专项时延测试2项通过（包含六种 LB/CC 初始化及交付排空）；完整 unittest 回归39项通过。三种LB的冻结交付事件未改变，仅更新fixture时延配置与构建身份。

## 2026-11-02：用户选择 REPS 默认 MTU

当前配置替代前述4230 B wire版本：MTU 4150 B，逻辑头/ACK 64 B，MSS 4086 B。完整包和尾包的buffer与wire均为实际payload+64 B，裁剪后64 B；不额外叠加38 B以太网开销，与htsim Packet::size()的队列/序列化口径一致。

保留400 Gbps、两层四跳路径、1 us/链路、0交换机额外处理。满包初始RTT = 8 us + 4 × (4150+64) × 8 / 400 Gbps = 8.33712 us；BDP = 416856 B；NSCC maxwnd = 625284 B。REPS本地payload预算floor(BDP/4086)=102；FC wire预算ceil(BDP/4150)=101。

CSV流量保留请求的总字节数，允许任意正字节长度，按4086 B分段并发送短尾包。内置旧工作负载的4096 B是原始负载规模单位，保持总负载字节数；不再作为网络分包长度。传输确认、重传、应用可用字节数和被动观测使用实际payload长度。

上游依据：REPS_EuroSys_Artifact b751588745b57e8264ce22d9a40df67bdedd62c0，main_uec.cpp的packet_size=4150、uec.cpp的_hdr_size=64及_mss=_mtu-_hdr_size。历史runs与历史分析报告保留原配置，不能用其中的4192/4230常量解释新运行。

REPS MTU版本验证：构建通过，40项完整unittest回归通过（72.416 s）。覆盖小包/尾包、丢包与ACK blackout重传、裁剪头64 B计账，以及三种LB各4718592 B精确交付和最终排空。
