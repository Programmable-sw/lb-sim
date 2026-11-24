# 自适应水线实现与验收状态

保留固定 `--trim-threshold 100`（100KiB）。启用新算法：

```
--trim-threshold 100 --trim-adaptive-gamma 0.5 --trim-poll-us 2 --trim-writeback-us 1
```

启用自适应后100不作为下限或第二判定：实际门限完全来自安装的K。`--trim-threshold off`不允许同时启用自适应。没有增加policy体系。

每2us对Leaf下联队列采样，按rho=gamma/(8+gamma)、K=floor(rho*(F+q))计算；1us后写回。数据包仍在原admission位置检查真实下游PAUSE和完整包准入后的队列量，超过安装门限才裁剪。不追加实时Ingress guard、不改ECN、CC、NACK、PFC、MMU。

F来自实际MMU Shared Free，q来自原数据队列物理内存计数。模型有独立Reserve/Headroom，因此这是明确的公式映射，不是B减所有egress占用的理想全共享模型。rounddown为字节取整，当前无hardware cell模型。

最坏首次响应包括到下一轮轮询的等待及1us写回。未安装门限前禁用；非PAUSE快照安装无穷门限；已恢复出口受实时PAUSE门控保护，不受陈旧门限误裁剪。快照过时与多个出口共同积压的风险作为性能评估内容，不隐藏处理。

## 已通过检查

- C++公式单元测试：数值、gamma方向、Shared消耗方向、零占用。
- 真实网络测试：16条流，NIC112/113真实PFC、实际trim、1us安装延迟、安装值与公式一致、裁剪时出口确实PAUSE、唯一交付和最终排空。
- 同输入NoFault自适应：无裁剪。
- 关闭自适应：小规模旧冻结二进制与新二进制输出一致（扣除早已有的switch_mode_config扩展）。

测试命令：
```
g++ -std=c++11 -Iexperiments/pretrim/src experiments/pretrim/tests/test_adaptive_threshold.cpp -o /tmp/test_adaptive_threshold
/tmp/test_adaptive_threshold
python3 -m unittest discover -s experiments/pretrim/tests -p test_adaptive_network.py -v
python3 -m unittest discover -s experiments/pretrim/tests -p test_lossy_switch.py -k default -v
```

冻结二进制SHA256：`6e1de31b44c9235e43fb5980e0acebb2f686557c2b401a4a6118761163d5cd97`。
完整源码快照和构建身份：`experiments/pretrim/results/adaptive-threshold-20261110/`。

## 性能评估尚在执行

OPS seed41先72点，消费300/200/100/0G × 持续100/200/400us × B0/S100/gamma0.25/0.5/1/2。
B0/S100也在新构建上执行，避免混用构建。原输入CSV逐字节相同。
`RESULTS.csv`保存绝对值；`PAIRED.csv`保存相对B0/S100改善；`PROGRESS.json`记录执行状态。
后台服务：`adaptive-threshold-ops-20261110.service`。

暂不推荐任何gamma。优先评估健康A2A-B隔离、实际PFC等待和受阻目的流FCT的共同权衡；再增加无扩散Permutation反例并固定候选跨LB验证。不能将筛选结果声称为独立多seed泛化结论。
