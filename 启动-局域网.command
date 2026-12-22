#!/bin/bash
# macOS：双击运行。首次若提示“无法打开”，请右键点击本文件 → 打开。
cd "$(dirname "$0")"
PY=""
for c in python3 /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "没有找到 Python 3.9 或更高版本。请在终端执行 xcode-select --install，或到 https://www.python.org/downloads/ 安装后重试。"
  read -r -p "按回车键退出…" _
  exit 1
fi
exec "$PY" -X utf8 app.py --lan
