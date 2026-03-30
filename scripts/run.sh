#!/usr/bin/env bash
# 单次采集 / 前台循环采集
# 用法：
#   ./scripts/run.sh              # 单次采集
#   ./scripts/run.sh --daemon 30  # 每 30 秒循环采集

set -euo pipefail
cd "$(dirname "$0")/.."
python3 src/collect.py "$@"
