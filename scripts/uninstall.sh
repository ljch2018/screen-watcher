#!/usr/bin/env bash
# 卸载 launchd 后台服务

set -euo pipefail
cd "$(dirname "$0")/.."
python3 src/collect.py --uninstall
