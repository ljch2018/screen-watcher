#!/usr/bin/env bash
# 安装 launchd 后台服务（开机自启，默认每 10 秒采集一次）
# 用法：
#   ./scripts/install.sh        # 默认 10 秒间隔
#   ./scripts/install.sh 30     # 自定义 30 秒间隔

set -euo pipefail
cd "$(dirname "$0")/.."

INTERVAL="${1:-10}"
python3 src/collect.py --install "$INTERVAL"
