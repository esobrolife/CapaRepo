#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 有些電腦只有 python，也可能是 2.x，要找到 3.9 以上的才用
for PY in python3 python; do
  if "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
    exec "$PY" "${SCRIPT_DIR}/setup_links.py" "$@"
  fi
done
echo "需要 Python 3.9 以上，請到 https://www.python.org/downloads/ 安裝。如果跳出安裝開發者工具的視窗，按安裝也可以，完成後再執行一次。" >&2
exit 1
