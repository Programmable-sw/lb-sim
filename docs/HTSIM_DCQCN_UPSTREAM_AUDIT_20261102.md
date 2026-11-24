# REPS / UET / SimAI 上游 DCQCN 核查（2026-11-02）

结论：REPS 与 UET 的 htsim **确实包含基于速率、CNP 和 pacing 的 DCQCN**，不能套用此前 Broadcom DCTCP/PFC 近似的结论。两仓库的 `htsim/sim/dcqcn.cpp` 在本次检出版本逐字节相同。SimAI 当前官方仓库找到的是 **ns-3 后端的 Mellanox DCQCN**，未找到 htsim 后端；不能把它称为“SimAI htsim 参数”。

本次仅在 `/tmp/htsim-audit` 克隆并静态审阅官方源码，未修改、编译或运行本仓库模拟器。审阅版本是查询时 HEAD，并不声称它们就是论文发表时的版本。

| 仓库 | 固定提交 |
|---|---|
| tommasobo/REPS_EuroSys_Artifact | `b751588745b57e8264ce22d9a40df67bdedd62c0` |
| ultraethernet/uet-htsim | `65ea315b25725df9791a5b93b61cbd6938cba0a8` |
| aliyun/SimAI | `a57d765c5478f319c5f5ab6fdc53f9cc7f461743` |
| SimAI 固定的 ns-3-alibabacloud 子模块 | `3e0c7c1bfbbe9f77890ddcf5e5b9c79fc6dd7437` |

## REPS / UET htsim

[REPS 类默认值与构造器](https://github.com/tommasobo/REPS_EuroSys_Artifact/blob/b751588745b57e8264ce22d9a40df67bdedd62c0/htsim/sim/dcqcn.cpp#L19-L50)、[UET 对应源码](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L19-L50)：

| 参数 | 实际值 / 语义 |
|---|---|
| AI (`_RAI`) | 构造器传入链路速率 / 20，即 5%；400Gbps 时 20Gbps |
| HAI (`_RHAI`) | 链路速率 / 10，即 10%；400Gbps 时 40Gbps |
| 恢复 / CC 更新周期 | 55μs (`_cc_update_period`) |
| 独立降速 timer | 无；每次收到 CNP 立即降速 |
| α 更新周期 | 使用同一 55μs 阈值，见下述实现问题 |
| CNP 最小间隔 | 50μs，接收端生成/合并 CNP |
| FAST (`_F`) | 5，timer 与 byte 两种阶段计数共同判定 |
| byte threshold (`_B`) | 10,000,000 bytes，十进制 10MB |
| α 初值 / gain | 1 / 1⁄256 |

静态初值 `_RAI=0, _RHAI=0` **不是运行时值**：每次构造 DCQCNSrc 都会重写为 link/20、link/10。速率单位为 bits/s（[类型定义](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/config.h#L44)）。

[降速过程](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L54-L75)：先保存 `RT=RC`，按旧 α 执行 `RC *= 1-alpha/2`，然后更新 α，清零 timer/byte 阶段计数，更新 pacing。α 初始为 1 时首次 CNP 降至半速。

[恢复算法](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L78-L143)：`max(T,BC)<=F` 时平均当前/目标速率；`min(T,BC)>F` 时目标增加 `(min(T,BC)-F)*RHAI`；其余情况目标增加 RAI，再平均。timer 与发送字节计数均能触发 increaseRate；发送速率封顶 link。它与 ns-3 的单 timer 阶段机不等价，不能直接按同名 FAST 比较。

[接收端 CNP](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L204-L237) 为 ECN 驱动，每 50μs 最多发一次，期间标记累计后由事件触发后续 CNP。

实现局限需保留：

- [头文件](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.h#L43-L47) 把 `_alpha` 声明为 **static**，因此所有 DCQCN 源共享 α；AI/HAI 也为 static，异构链路源构造会重写全局增量。
- [事件处理](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L128-L143) 在 α 衰减后没有更新 `_last_alpha_update`。因此不能把 55μs 宣称为严格周期的 α timer；阈值通过后后续源事件仍可再次衰减。
- 每个源事件先调用 `RoceSrc::doNextEvent()`；没有独立的 decrease interval。50μs 是 **接收端 CNP gate**，不是发送端独立降速 timer。

[REPS 开关和实例化](https://github.com/tommasobo/REPS_EuroSys_Artifact/blob/b751588745b57e8264ce22d9a40df67bdedd62c0/htsim/sim/datacenter/main_roce.cpp#L107-L110)、[源实例化](https://github.com/tommasobo/REPS_EuroSys_Artifact/blob/b751588745b57e8264ce22d9a40df67bdedd62c0/htsim/sim/datacenter/main_roce.cpp#L502-L505)；[UET 对应开关](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/datacenter/main_roce.cpp#L106-L109)、[源实例化](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/datacenter/main_roce.cpp#L516-L519)：需 `-dcqcn` 才选择 DCQCNSrc，默认布尔值为 false。检索两完整树的 `DCQCNSrc::_*` / `DCQCNSink::_*`，未发现 dcqcn.cpp 外的静态参数赋值；未发现实验脚本对这些参数的覆盖。**存在实现不等于 REPS 论文实验采用了该类**，本审阅未建立后者证据。

## SimAI：ns-3 的类默认值与随仓库配置不同

[官方子模块声明](https://github.com/aliyun/SimAI/blob/a57d765c5478f319c5f5ab6fdc53f9cc7f461743/.gitmodules#L9-L12) 与固定 gitlink 指向 ns-3-alibabacloud；[构建脚本](https://github.com/aliyun/SimAI/blob/a57d765c5478f319c5f5ab6fdc53f9cc7f461743/scripts/build.sh#L15-L25) 拷贝 ns-3 后端。当前完整 SimAI 树不含 htsim 文本命中。本结论限定于上述提交，未穷尽历史、私有分支和外部 forks。

[ns-3 类默认值](https://github.com/aliyun/ns-3-alibabacloud/blob/3e0c7c1bfbbe9f77890ddcf5e5b9c79fc6dd7437/simulation/src/point-to-point/model/rdma-hw.cc#L76-L104) 与 [SimAI.conf](https://github.com/aliyun/SimAI/blob/a57d765c5478f319c5f5ab6fdc53f9cc7f461743/astra-sim-alibabacloud/inputs/config/SimAI.conf#L14-L24)：

| 参数 | ns-3 类默认 | 随仓库 SimAI.conf |
|---|---:|---:|
| RateAI | 5Mb/s | 50Mb/s |
| RateHAI | 50Mb/s | 100Mb/s |
| RPTimer | 1500μs | 900μs |
| RateDecreaseInterval | 4μs | 4μs |
| AlphaResumInterval | 55μs | 1μs |
| FastRecoveryTimes | 5 | 1 |

配置 `CC_MODE 1`；[前端属性赋值](https://github.com/aliyun/SimAI/blob/a57d765c5478f319c5f5ab6fdc53f9cc7f461743/astra-sim-alibabacloud/astra-sim/network_frontend/ns3/common.h#L900-L915) 确认这些配置映射到 RdmaHw。表格右列是随仓库示例配置，**不是每次实际实验都必然采用的值**；应再以所用配置文件确认。

[实现明确标注 Mellanox DCQCN](https://github.com/aliyun/ns-3-alibabacloud/blob/3e0c7c1bfbbe9f77890ddcf5e5b9c79fc6dd7437/simulation/src/point-to-point/model/rdma-hw.cc#L811-L875)，α、降速、恢复分别调度；`MicroSeconds(...)` 确定上述 timer 单位。CNP 设置反馈位，降速检查按 α 乘性减速并重置恢复阶段；[阶段机](https://github.com/aliyun/ns-3-alibabacloud/blob/3e0c7c1bfbbe9f77890ddcf5e5b9c79fc6dd7437/simulation/src/point-to-point/model/rdma-hw.cc#L878-L930) 在 stage<FAST 时快速恢复、等于 FAST 时 AI、超过时 HAI。AI/HAI 是目标速率增量，随后当前速率与目标平均。此处 HAI 每阶段固定加 RHAI，不是 htsim 中乘以计数差的公式。

因此可以引用 REPS/UET 的真实 rate DCQCN 作为上游算法来源，但应明确保留其 static α 和事件调度问题；也可以引用 SimAI/ns-3 的独立 timer 模型，但必须注明后端、提交、配置覆盖。不能把不同实现的数值拼成一个所谓统一“原版 DCQCN 默认值”。

## 2026-11-03复审与默认配置

用户指定后续默认名称为 **DCQCN**，即当前HPCC参考实现，ECN=800/3200KiB、pmax=0.2。`run_regular.py` CLI默认`--dcqcn-profile dcqcn`，写入profile/label与完整argv；其内部historical command builder、旧矩阵脚本和底层二进制默认值保留，避免改变已存实验复现语义。`--dcqcn-profile legacy-fixed`保留降速修正版，使用同一800/3200KiB水线；historical选择旧入口配置。该预设仅作用于DCQCN QP，不改变混合负载A2A所选CC。已有结果标签不回写重命名；hpcc是历史模型标识，DCQCN是本项目选定默认配置的名称。

### 上游水线并不统一

本次联网重新读取HPCC master、ConWeave main及上文固定UET提交。下表带宽缩放是根据脚本公式计算，不表示重新运行了上游模拟器。

|实现/入口|ECN配置|400G AI/HAI|恢复周期 / FAST|
|---|---|---|---|
|HPCC simulation/run.py DCQCN|Kmin=100×bw/25，Kmax=400×bw/25，400G端口为1600/6400KB，pmax=.2|.08/.8Gbps|300μs / 1|
|ConWeave run.py|各注册速率固定100/400KB，pmax=.2|.16/.4Gbps|300μs / 1|
|REPS/UET main_roce.cpp -dcqcn N|单阈值K=N×包长；不是main_uec的.2/.8BDP概率水线|20/40Gbps|55μs / 5，双计数器|
|本项目选定DCQCN|800/3200KiB，pmax=.2|.08/.8Gbps|300μs / 1|

[HPCC run.py](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/master/simulation/run.py#L96-L104)、[ConWeave run.py](https://github.com/conweave-project/conweave-ns3/blob/main/run.py#L340-L355)、[UET main_roce](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/datacenter/main_roce.cpp#L106-L110)。HPCC的[ConfigEcn](https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/master/simulation/src/point-to-point/model/switch-mmu.cc#L108-L110)将脚本阈值乘1000；本项目CLI的KiB乘1024，数值相同也有2.4%的字节差。ConWeave的低水线搭配不同AI/HAI和1000B payload，不能只把阈值搬过来就宣称完整对齐。

当前BDP=416856B。默认819200/3276800B约为1.965/7.861BDP；两种窗口CC的87150/336150B约为.209/.806BDP。400G下单出口排空Kmin/Kmax的时间分别为16.384/65.536μs与1.743/6.723μs。它们是队列字节量的排空时间，不是实测RTT或必然排队时延，但显示出两组参数允许的队列尺度明显不同。

### 降速修正版静态复审

本轮没有修改降速修正版算法。其α初值1、先按旧α乘性降速再EWMA更新的顺序与固定版本UET DCQCN一致；但完整恢复机制不同：

- 本项目`DcqcnState::recover()`使用一个recovery_stage，timer和累计ACK字节均推进它；上游分别维护T/BC，以max/min决定阶段。
- 本项目HAI为每次固定增量，上游HAI乘以min(T,BC)-F；本项目AI/HAI=5/50Gbps，上游400G构造器是20/40Gbps。
- 本项目字节阈值10MiB、统计ACK字节；上游10,000,000B、统计发送序列推进字节。
- 本项目α是每流独立状态；上游该版本为static共享α，且α衰减分支未推进last_alpha_update。后者不是应该照搬的正确性依据。
- 本项目恢复timer在CNP后重新计时，α衰减与恢复回调耦合；它不是ns-3独立周期α更新模型。

代码依据：本项目`experiments/pretrim/src/protocols.h`的DcqcnState、`main.cpp`的dcqcn_recovery_tick；上游[dcqcn.cpp](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.cpp#L54-L143)及[dcqcn.h](https://github.com/ultraethernet/uet-htsim/blob/65ea315b25725df9791a5b93b61cbd6938cba0a8/htsim/sim/dcqcn.h)。因此称为“降速修正版”是准确的，称为“完整原文献/上游DCQCN”则不准确。此处指出模型差异，并未通过消融确定哪一项导致FCT差距。

### GitHub与论文能否佐证新CC的巨大优势

检索了REPS artifact、UET htsim、HPCC、ConWeave，以及[craiciu/sigcomm25-ethernet-ai-tutorial](https://github.com/craiciu/sigcomm25-ethernet-ai-tutorial)。没有在这些已检查资料中找到与本项目相同拓扑、WebSearch流列表、包长、ECN参数、反馈及传输条件的三CC配对基准，因此不能用它们证明当前测得的倍率具有普遍性。

[REPS论文](https://htor.inf.ethz.ch/publications/img/bonato-reps.pdf)的NIC congestion control小节明确说明，各仿真基线使用同一DCTCP变体；其性能主张针对负载均衡。它不是DCTCP variant相对DCQCN的CC优劣实验。项目中的dctcp_variant按ACK直接加减窗，也不能等同于α平滑的标准DCTCP。

[UET仓库说明](https://github.com/ultraethernet/uet-htsim#purpose-and-scope)明确其并非完整UET实现或标准；[SIGCOMM教程](https://github.com/craiciu/sigcomm25-ethernet-ai-tutorial#purpose-and-scope)说明采用理想化sprayed transport。代码存在、采用NSCC和完整系统性能结论是三个不同层次的证据。

本项目50% REPS下，默认DCQCN短流P95=53.31μs，DCTCP variant=14.80μs（3.60倍差）；长流P95=1217.10与818.24μs（1.49倍差），不是所有指标都差数倍。NSCC对应21.65/738.93μs。结果可支持“这些配置组合在本批流量中更好”，尚不能支持“新CC本质上普遍优于合理调参DCQCN”。控制器、初始在途约束、ECN水线、pmax同时不同，且当前到达窗口只有1ms，300μs恢复周期使启动/短期行为很重要。

后续有辨别力的检查是同水线同pmax对照、逐流速率/在途字节/源等待与队列分解，以及更多种子和更长到达窗口。它们是后续验证建议，本次没有把它们冒充已完成实验，也没有更改已有84点结果。
