#!/usr/bin/env bash
set -eu

# 运行配置
EXPERIMENT=AB-A2A                                       # single10 / incast-victim / AB-A2A / MoE-A2A / all
CC=mprdma_cc                                            # dcqcn / mprdma_cc / nscc
RATES=(50 100 200)                                      # 慢 NIC 消费速率（Gbit/s），可选一档或多档
POLICIES=(off ndp tail fixed smart1 smart2 smart3)      # off / ndp / tail / fixed / smart / smart1 / smart2 / smart3
LABEL_VALUES=true                                       # true / false，是否在柱顶显示数值
OUT=experiments/pretrim/results/local                   # 输出根目录

study="$(dirname "$0")/experiments/pretrim/studies/snapshot_beta"
scenes=(single10 incast-victim AB-A2A MoE-A2A)
usage() {
    echo "Edit the configuration at the top and run $0, or use: $0 {single10|incast-victim|AB-A2A|MoE-A2A|all} [--cc CC] [--rate Gbps ...] [--policies POLICY ...] [--label-values] [--out DIR]"
}
if (( $# == 0 )); then
    cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
    study=experiments/pretrim/studies/snapshot_beta
    set -- "$EXPERIMENT" --cc "$CC" --policies "${POLICIES[@]}" --out "$OUT"
    case "$LABEL_VALUES" in
        true) set -- "$@" --label-values ;;
        false) ;;
        *) echo "LABEL_VALUES must be true or false" >&2; exit 2 ;;
    esac
fi
case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    all) ;;
    single10|incast-victim|AB-A2A|MoE-A2A) scenes=("$1") ;;
    *) usage >&2; exit 2 ;;
esac
shift
for scene in "${scenes[@]}"; do
    python3 "$study/compare.py" "$scene" --rate "${RATES[@]}" "$@"
done
