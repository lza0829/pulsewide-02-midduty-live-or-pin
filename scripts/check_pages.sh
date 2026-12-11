#!/bin/sh
# 对运行中的观测栈做跨页口径合取检查（默认直连控制面 13300，顺带核 web 8300）。
# 用法：scripts/check_pages.sh [api_base] [web_base]
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
exec python3 -I harness/page_check.py "$@"
