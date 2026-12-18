#!/bin/bash
# 便携终端系统 v2.0 · 双击运行
cd "$(dirname "$0")" || exit 1

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export LANG="zh_CN.UTF-8"
export PYTHONUTF8=1

PY="/usr/bin/python3"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
  clear
  echo ""
  echo "  ❌ 没找到 Python3。"
  echo "     在终端运行下面这句安装（会弹出安装窗口）："
  echo "     xcode-select --install"
  echo ""
  read -r -p "  按回车关闭…" _
  exit 1
fi

clear
"$PY" "$PWD/主程序.py"

echo ""
read -r -p "  按回车关闭窗口…" _