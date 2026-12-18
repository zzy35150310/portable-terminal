#!/bin/bash
# 便携终端系统 · macOS App 启动器
# 1) 把 App 里的程序和数据拷到可写的用户目录（从只读 DMG 直接运行也能保存配置、聊天记录和导入的网站）
# 2) 用 Terminal 打开「启动.command」，在终端窗口里运行主程序
set -u

BUNDLE="$(cd "$(dirname "$0")/../.." && pwd)"
RES="$BUNDLE/Contents/Resources"
DATA="$HOME/Library/Application Support/PortableTerminal"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$BUNDLE/Contents/Info.plist" 2>/dev/null || echo 1.0)"
STAMP="$DATA/.bundle-version"
OLD="$(cat "$STAMP" 2>/dev/null || true)"

mkdir -p "$DATA" || {
  /usr/bin/osascript -e 'display alert "便携终端系统" message "无法创建数据目录：~/Library/Application Support/PortableTerminal"' >/dev/null 2>&1
  exit 1
}

# 程序文件：有变化就同步（不会动 配置.json / 聊天数据 / 我的网站 里的用户内容）
for f in "$RES"/*; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  case "$base" in
    配置.json|relay_nodes.json|relay.log) continue ;;
  esac
  if [ ! -e "$DATA/$base" ] || ! cmp -s "$f" "$DATA/$base"; then
    cp "$f" "$DATA/$base" || exit 1
  fi
done
chmod +x "$DATA/启动.command" 2>/dev/null || true

# 内置目录：App 版本变了（或第一次运行）就整体刷新；「我的网站」只在没有时放一份示例，从不覆盖用户导入的网站
refresh=0
if [ "$OLD" != "$VERSION" ] || [ ! -d "$DATA/应用" ]; then
  refresh=1
fi
if [ "$refresh" = "1" ]; then
  for d in 应用 资源库 预览图; do
    if [ -d "$RES/$d" ]; then
      rm -rf "$DATA/$d"
      cp -R "$RES/$d" "$DATA/$d" || exit 1
    fi
  done
  if [ ! -d "$DATA/我的网站" ] && [ -d "$RES/我的网站" ]; then
    cp -R "$RES/我的网站" "$DATA/我的网站" || exit 1
  fi
  printf '%s\n' "$VERSION" > "$STAMP"
fi
if [ ! -d "$DATA/我的网站" ] && [ -d "$RES/我的网站" ]; then
  cp -R "$RES/我的网站" "$DATA/我的网站" || exit 1
fi

LAUNCHER="$DATA/启动.command"
if [ ! -f "$LAUNCHER" ]; then
  /usr/bin/osascript -e 'display alert "便携终端系统" message "缺少 启动.command，请重新安装。"' >/dev/null 2>&1
  exit 1
fi
chmod +x "$LAUNCHER"

# 打开 Terminal 并在终端窗口里运行（Finder 启动时 PATH 含 /usr/bin，走系统 open）
open -a Terminal "$LAUNCHER"
