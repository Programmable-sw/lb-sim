# Permutation补充：验证S100受阻流损失能否回退

原A2A扫描继续，不替换或修改。新增OPS seed41的72点，使用同一冻结二进制
`6e1de31b44c9235e43fb5980e0acebb2f686557c2b401a4a6118761163d5cd97`。

负载逐字节复用原纯Permutation：128张NIC，一对一跨Leaf，128条4MiB流，50us启动，无额外背景流。其中只有两条流去112/113，其余126条去健康目的端。

NIC112/113消费下降：300/200/100/0Gbps × 100/200/400us。
方案：B0、S100、自适应gamma0.25/0.5/1/2。轮询2us、写回1us，其余机制不变。
优先执行0G/200us六点，随后完成其余全部配置，不按结果删选。

主要判据是受阻流相对B0的额外FCT是否回退，而非仅减少Trim：

`损失回退率 = (FCT_S100 - FCT_adaptive) / (FCT_S100 - FCT_B0)`。

仅当S100比B0慢超过1us时报告该比例，否则标NA，防止近零分母夸大。
同时记录两条受阻流逐流FCT、126条健康流平均/最大FCT、全通信完成时间、PFC、重传、RTO与资源检查。

跨负载选择gamma时必须同时考虑A2A的隔离能力与Permutation的损失回退。不能用本来无PFC扩散的Permutation单独证明gamma安全。

执行：`python3 experiments/pretrim/run_adaptive_permutation.py`。
结果：`experiments/pretrim/results/adaptive-permutation-20261110/`。
