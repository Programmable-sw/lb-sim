# OPS Victim固定与自适应水线复跑

用户指定原Victim负载，不采用新增健康Incast压力负载。

- 使用adaptive-threshold-20261110冻结二进制及源码快照。
- 复用event-driven-trimming-nack-20261110的OPS流量输入，逐字节哈希校验。
- seed41；NIC112/113在50us降至0/200Gbps，持续50/100/200us。
- 每条件比较B0、100KiB、400KiB、gamma0.25、gamma0.5，共30点。
- 自适应2us轮询、1us写回；普通NACK降窗；FC关闭；其余参数沿用原命令。
- 同一构建重跑B0及固定阈值，避免混用构建；所有旧结果保持不变。
- 两进程独立任务服务执行，保存冻结配置、每点命令、资源用量、trace和退出状态。
- 每点检查唯一交付、物理守恒、排空；失败则报告，不删除负样本。
- 逐点更新RESULTS.csv、PAIRED.csv及COMPARISON.md，完成30点后停止。

执行：`python3 experiments/pretrim/run_adaptive_victim.py`。
主结果为两A2A完整JCT、Victim长短平均FCT、Blocked长短平均FCT，并列Fabric PAUSE、Trim、重传、RTO及metadata拒收。
