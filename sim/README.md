# htsim 内核与示例

从仓库根目录运行 `make -C sim` 构建内核、基础协议测试和数据中心仿真器。[基础测试](tests/)用简单拓扑检查协议行为。[历史程序](datacenter/old_tests/README)有单独的构建入口。

| NDP 示例 | 观测内容 |
|---|---|
| [邻近流受害](EXAMPLES/collateral/README.md) | 同一 ToR 上的突发 incast 如何拖慢另一台主机的长流。 |
| [多源打一](EXAMPLES/incast_shortflows/README.md)和[规模扫描](EXAMPLES/incast_scaling/README.md) | 流完成时间、初始窗口和重传开销如何随发送端数量变化。 |
| [同时收发](EXAMPLES/in_and_out/README.md) | 一个源向多台主机发送时，热点接收端如何分配带宽。 |
| [置换通信](EXAMPLES/permutation/README.md)和[慢链路](EXAMPLES/failure/README.md) | 全网一对一通信的吞吐分布，以及单条核心链路降速时的路径选择。 |

三层 FatTree 另有[顺序全互连](../experiments/fattree-all-to-all/README)、[喷洒与 ECN 选路](../experiments/fattree-spraying/oblivious_trim_ecn/README)和[路径数量对照](../experiments/fattree-spraying/spray_comparison/README)。

慢 NIC、动态 PFC 和事件驱动裁剪实验见[项目首页](../README.md)。
