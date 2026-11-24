# DCQCN默认配置（2026-11-10）

用户确认将此前六场景选定的稳定性折中配置设为默认。本次仅改变默认参数和配置报告，不改α、降速、恢复算法。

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
|单次降速保留比例|至少90%，最大降幅10%|
|降速系数|RPG_GD=11，乘数max(1−α/2,0.9)|
|QP初速|20 Gbps；可由显式参数或逐流初速覆盖|
|最低速率|1 Mbps|
|首次CNP特殊立即降速|关闭，进入普通反馈流程|
|clamp_target|关闭|
|ECN范围|所有交换机出口，包括源leaf和末跳|

该配置针对当前400Gbps实验选出，并不保证所有场景稳定；2QP仍有明显振荡。50是已有样本的统一折中，不是全局最优。

## 入口及兼容性

- `experiments/pretrim/run_regular.py`的默认`dcqcn`配置现在使用上述参数。
- 直接使用仿真器且启用`--cc dcqcn`时，省略`--dcqcn-model`也采用所选配置；默认cc开关本身未改变。
- 显式`--dcqcn-model dcqcn`是所选配置别名，输出实际模型名仍为`nvidia-barre`。
- 显式`--dcqcn-model nvidia-barre`保留历史工厂初值，以免已有研究脚本悄然改变；要调用新默认请用`dcqcn`别名或完整参数表。
- `--dcqcn-model mlx`、legacy系列和hpcc_dcqcn_profile.py保留；run_regular的historical入口显式绑定原mlx。
- 显式CLI覆盖仍生效。历史实验目录及快照二进制不变。
- 修正了resolved_config对nvidia-barre恢复周期、AI/HAI、字节门限误报历史值的问题。

[机器可读参数](../experiments/pretrim/dcqcn_default_parameters.json)；[参数CLI生成器](../experiments/pretrim/dcqcn_default_profile.py)。实验的同步启动、2/4打1拓扑、QP数量不是CC默认参数。

## α如何更新

实现位于`src/dcqcn_mlx.h`的advance_alpha/on_cnp_at，以及`src/dcqcn_mlx_events.inc`。

1. 首次CNP之前α保持初始值1，不开启逻辑α时钟。低初速QP仍从首次实际发送开始独立启动增速，这是本项目扩展。
2. 首次CNP把当前时间设为α周期起点，同时置alpha_cnp和decrease_cnp标志；没有特殊立即降速。
3. 后续CNP到达时，先结算已经结束的1μs周期，再把本周期“收到过CNP”设为真。同周期多个CNP只计一次，不按包数重复累加g。
4. 每4μs降速检查、每30μs恢复、字节门限恢复也调用advance_alpha，补算到当前时刻。
5. 对每个结束的周期，alpha=(1−g)alpha+g×I(该周期收到过CNP)。连续n个无CNP周期可乘(1−g)^n一次补算。边界采用左闭右开周期，恰在边界的CNP属于新周期。

因此是“1μs逻辑周期＋事件驱动补算”，不是每1μs都创建一个独立仿真回调，也不是每个CNP直接增加一次alpha。采样未结算的内部字段可能是旧值，控制动作前会补算。

## NVIDIA、BARRE、PCC的对应边界

NVIDIA DOCA 3.5的DCQCN参数表给出DCE_TCP_RTT默认1μs，算法说明按该周期判断是否收到CNP。当前逻辑周期和二值CNP语义与之对应。

BARRE论文6.3节表2列出CNP 0–2μs、降速检查1–4μs、增速间隔20–100μs等调参范围，**未列出α更新周期建议**。其中rpg_alpha_rate标注的是增速幅度，不能当成平滑α的更新时间或g。故只能说当前1μs符合NVIDIA文档默认，不能说BARRE明确推荐1μs。

PCC是可编程事件处理框架，原生DCQCN与用户PCC程序是互斥执行路径，不能把PCC直接等同某一份固定DCQCN程序。当前按事件时间戳维护状态的形式可用于PCC算法设计，但没有NVIDIA原生DCQCN固件的逐事件/逐位对照。

差异至少包括：当前double计算α，初值精确1，而NVIDIA表述采用10位定点且初值1023/1024；当前使用仿真降速/恢复定时器和本地低初速启动扩展，没有模拟PCC事件采样/合并、DPA调度延迟或硬件定点舍入。因此应称“参考NVIDIA公开DCQCN逻辑的仿真”，不是“已证明与NVIDIA PCC硬件行为完全相同”。

资料：
- [NVIDIA DCQCN参数](https://networking-docs.nvidia.com/doca/archive/3-5-0/dcqcn-cc-parameters)
- [NVIDIA DCQCN算法](https://networking-docs.nvidia.com/doca/archive/3-5-0/dcqcn-cc-algorithm)
- [原生CC与用户PCC执行路径](https://networking-docs.nvidia.com/doca/archive/3-5-0/congestion-control-infrastructure)
- [DOCA PCC事件接口](https://networking-docs.nvidia.com/doca/archive/3-5-0/doca-pcc)
- [BARRE论文](https://www.usenix.org/system/files/atc25-peng-yajuan.pdf)

## 验证

- 默认profile与α补算测试2项、regular入口4项、历史NVIDIA模型8项、显式HPCC末跳ECN回归1项，共15项通过。
- 20QP、5ms观测：新默认（省略调参项）与先前实验快照的显式选定参数，246559条选定事件的SHA256完全一致；包含实际发送、队列入出、ECN、CNP和调速事件。
- 长流在固定观测窗内尚未排空，故不要求整体run_valid/完成率；单独核验MMU、headroom、串行化、暂停发送及丢包约束。
- [逐事件核验及完整命令](../experiments/pretrim/results/dcqcn-default-validation-20261110/VERIFICATION.json)

## 本地分支默认入口同步

本地两个分支的正式DCQCN入口已使用同一套源码与默认参数：

- `pre-trimming`：`/home/user/csg-htsim`。
- `master`：独立工作区`/home/user/csg-htsim-master-defaults`，新增`experiments/pretrim`模块；旧`experiments/pfc_pretrim_v7g/current/build.py`与`run_regular.py`转接新入口。

迁移保留历史实验源码、冻结快照和显式legacy/mlx配置，方便复现实验；它们不代表当前默认DCQCN。两个工作区的修改尚未提交、未push，当前主工作区仍在pre-trimming。master独立编译成功，15项回归通过，旧regular入口生成的新默认命令已检查。

当前实现更接近HPCC/mlx一系的独立α、降速及恢复状态机，在此基础上加入NVIDIA风格的显式CNP、字节恢复、降幅限制及低初速启动扩展，实际模型名为`nvidia-barre`；并不是旧legacy模型只替换参数。

跨分支核验：50份实现/配置文件SHA256一致；master新默认与pre-trimming新默认的246559条选定事件完全一致（20QP、5ms观察窗）。证据位于原工作区results/dcqcn-default-validation-20261110/MASTER_VERIFICATION.json。

## DCTCP_Variant默认水线（2026-11-10）

独立`--window-cc dctcp_variant`默认采用50/300 KiB、pmax=1；显式水线及`--ecn-bdp-profile uet`仍可覆盖。常规runner当前profile下的纯artifact DCTCP_Variant流量同样采用50/300；含DCQCN背景的B3共享队列仍保留DCQCN水线。此次只改水线默认，不修改IW或增减窗算法；复现推荐窗口实验仍显式指定`--window-cc-profile reps-mprdma --window-initial-cwnd bdp`。

同IW=1BDP、seed41、50ms观测、末25ms统计，出口均400Gbps：

|总QP|Kmin/Kmax KiB|队列均值±std KiB|Jain|
|---|---|---|---|
|2|50/300|67.32±4.55|0.999990|
|2|100/400|118.83±4.63|0.999999|
|2|85.1/328.3（0.2/0.8BDP）|100.94±4.52|0.999622|
|40|50/300|175.08±20.38|0.998910|
|40|100/400|242.39±19.27|0.999622|
|40|85.1/328.3（0.2/0.8BDP）|203.97±22.38|0.999446|

50/300主要优势是低排队且不欠吞吐，40QP相较100/400波动略大、公平性略低，并非全面占优。以上不是WebSearch FCT测试。

两工作区编译成功，6项既有入口/默认参数测试通过；两分支分别验证默认、显式100/400覆盖、UET覆盖，runner纯窗口/DCQCN/混合分流检查通过。

## 最终覆盖：DCTCP_Variant采用BDP水线（2026-11-10）

用户随后确认将DCTCP_Variant默认改为0.2/0.8 BDP、pmax=1，替代上一节的50/300默认。沿用此前REPS对齐实验及uet profile的整包向上取整：当前BDP=416856B，ceil(BDP/4150)=101包，Kmin=ceil(101×0.2)×4150=87150B（85.1074KiB），Kmax=ceil(101×0.8)×4150=336150B（328.2715KiB）。

独立窗口CC默认动态计算，显式每端口水线仍可覆盖；纯窗口runner使用`--ecn-bdp-profile uet`由仿真器计算。DCQCN及混合B3水线不变，IW和增减窗算法不变。两个本地工作区同步，未提交/push。
