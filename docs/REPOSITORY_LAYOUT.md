# 仓库布局与提交范围

当前主入口为 `experiments/pretrim/`，研究范围和运行示例见根目录 [README](../README.md)。

| 路径 | 内容与提交策略 |
|---|---|
| `sim/` | htsim 内核与原有示例，保留现有跟踪文件 |
| `experiments/pretrim/src/`、`tests/` | 当前模型与完整回归测试，提交 |
| `experiments/pretrim/*.py` | 当前实验入口、分析及必要共享依赖，提交 |
| `experiments/pretrim/studies/` | 当前快照水线实验入口与逐种子基准，提交 |
| `experiments/pretrim/cdfs/`、参数 JSON、观测 `.inc` | 输入与源码，提交 |
| `docs/` | 当前说明与历史报告，提交 |
| `experiments/pretrim/results/`、`runs/` | 本机实验结果与冻结输入，忽略 |
| `.build/`、缓存、`.local-archive/` | 构建产物与本地归档，忽略 |

旧脚本和数据的归档位置及恢复方法见 [清理记录](LOCAL_CLEANUP.md)。
[实验目录清单](EXPERIMENT_INVENTORY.csv)只索引当前本机保留的结果，
不代表结果已上传；`results/` 内的报告和 CSV 也不会随 Git 提交。
快照水线主方案可直接从源码构建，使用 `studies/snapshot_beta/` 中的基准回放。

提交前检查：

```bash
git status --short
git diff --check
git add --dry-run .
```

确认后暂存，检查 staged 差异再提交；当前工作区包含清理前已有的源码改动。
`.gitignore` 不会取消已跟踪文件或清除 Git 历史。
