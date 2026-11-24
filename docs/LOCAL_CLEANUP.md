# 水线模式清理

2026-10-24：当前主实现仅保留 Leaf 对应出口真实 PFC 门控的固定水线，默认 100 KiB。
Global、Ingress-risk、Ingress+Egress 并集的入口、计算实现及关联 runner 已移除。

本地结果及历史归档中删除 2,388 个明确的退役模式运行/快照/可执行文件目标，
原文件大小合计 18,200,401,220 B（约 16.95 GiB）；主清理中的 137 个混合 CSV
及补充归档表按模式过滤，共移除 843,420 行。大表采用流式过滤，保留其固定出口水线与无裁剪行。
删除的数据没有额外备份；未跟踪的原始数据不能由 Git 恢复。

最新 27 点暂停时长结果保留于
`experiments/pretrim/runs/b3-newops-pause-s400-v1/ALL_RESULTS.csv`，
含 3 LB × 50/100/200 μs × 无裁剪/100/400 KiB，均保留原构建与命令。
历史命名中的 S100/S400 只作为原数据标签，当前接口不再使用 policy 名称。

删除清单与过滤统计见本地 `experiments/pretrim/runs/MODE_CLEANUP_MANIFEST.json`。
Git 历史和暂存区未改写，未自动提交或推送。

构建成功；22 项测试通过。三种 LB 的 100/400 KiB 六组微型新旧对照中，
保留的 summary 字段逐项一致。接口细节见 [水线接口](WATERLINE_INTERFACE.md)。

## 2026-11-24：按当前研究方向收敛

保留 ρ 自适应/固定水线 Victim、Permutation、11 月 22–24 日 DCQCN 调优、
单发送端 PFC/速率观测，以及最新多 QP 与 headroom/XON 对照。
模拟器源码、全部回归测试、CDF、默认参数及依赖模块保留。

- 归档 109 个顶层脚本、37 个 results 批次，以及原 runs 中的旧数据。
- 当前保留 40 个顶层 Python 脚本、42 个 results 批次（含冻结输入依赖）。
- 最近 DCQCN 脚本另存至 `experiments/pretrim/studies/`，修正结果定位及分析脚本路径；原脚本与结果仍保留。
- 本次不删除实验数据，不改模拟器逻辑，不清理回归测试，不提交或推送。历史报告保留作参考。

本次归档根目录为 `.local-archive/cleanup-20261124/`，其中 `MANIFEST.json`
逐项记录原路径 `from` 和归档路径 `to`（均相对于仓库根目录）。
恢复时核对原路径没有新文件，再将对应 `to` 移回 `from`；不要直接覆盖新结果。
归档只减少工作目录杂项，不释放磁盘空间。

保留部分较早结果是为了满足脚本中的 `FROZEN.json`、`TASK.json`、源码快照
和冻结构建依赖，不表示这些旧结果属于当前实验结论。

逐项路径也见可提交的 [本次归档清单](EXPERIMENT_ARCHIVE_20261124.csv)；该清单不包含数据内容。

### 本次验证与已知限制

- 文档链接、Python 语法、归档清单与原路径一一对应、`git diff --check` 通过。
- 全量 unittest：109 项，19 个 failure、3 个 error（含子测试失败）。完整日志保存在本机归档的 `FULL_TEST_LOG.txt`。
- error 包括 ρ/暂停本地 ECN 测试需要显式 `TEST_BINARY`，以及旧 WebSearch fixture 不在本机当前结果树中；该 WebSearch 批次不在本次移动清单内。
- failure 包括历史“裁剪 NACK 不降窗”、入队 ECN 对照、headroom 分配计数和旧 FCT 上界断言。未为通过这些历史断言修改模型或测试。
- 当前主程序没有 `--trim-ingress-rho` 接线。ρ 集成验证必须指定 `results/ingress-margin-rho-20261118/htsim_pretrim` 等匹配的冻结构建，不能用主入口构建替代。
- 按匹配冻结构建定向验证 ρ、输入一致性、出队 ECN、DCQCN 默认配置、headroom 与三协议网络：12 项通过。日志位于同一归档的 `FOCUSED_TEST_LOG.txt`。

## 文档整理（2026-11-24）

保留当前实验设计、模型说明、默认配置及文件清单；其余 78 个文件与 `superpowers/` 历史计划目录移入 `.local-archive/docs-cleanup-20261124/`。未删除。归档路径映射见其中 `MANIFEST.json`，文档相对链接已按新路径调整。
