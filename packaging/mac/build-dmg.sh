#!/bin/bash
# 打包 macOS .app 和 DMG
# 用法：packaging/mac/build-dmg.sh [版本号，默认 1.0] [输出 dmg 路径，默认 ~/Desktop/便携终端系统-v版本.dmg]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
VERSION="${1:-1.0}"
OUT="${2:-$HOME/Desktop/便携终端系统-v${VERSION}.dmg}"
APP_NAME="便携终端系统"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/portable-terminal-dmg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

APP="$STAGE/$APP_NAME.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 1) 图标
mkdir -p "$STAGE/.build"
python3 "$HERE/make_icon.py" "$STAGE/.build/AppIcon.icns" >/dev/null
cp "$STAGE/.build/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
rm -rf "$STAGE/.build"

# 2) Info.plist（写入版本号）
sed "s/__VERSION__/$VERSION/g" "$HERE/Info.plist" > "$APP/Contents/Info.plist"

# 3) 启动脚本
cp "$HERE/launcher.sh" "$APP/Contents/MacOS/portable-terminal"
chmod 755 "$APP/Contents/MacOS/portable-terminal"

# 4) 程序与资源（不放个人 配置.json / 聊天数据）
cd "$ROOT"
for f in *.py README.md 使用说明.txt LICENSE 启动.command 启动.bat; do
  [ -f "$f" ] && cp "$f" "$APP/Contents/Resources/"
done
for d in 应用 资源库 我的网站 预览图; do
  [ -d "$d" ] && cp -R "$d" "$APP/Contents/Resources/$d"
done
find "$APP/Contents/Resources" \( -name '__pycache__' -o -name '*.pyc' -o -name '.DS_Store' \) -prune -exec rm -rf {} + 2>/dev/null || true
rm -f "$APP/Contents/Resources/配置.json" "$APP/Contents/Resources/relay_nodes.json"
rm -rf "$APP/Contents/Resources/聊天数据"
chmod 755 "$APP/Contents/Resources/启动.command"

# 5) 临时签名（本机自用；不改动系统证书）
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true

# 6) DMG 内容：App + 拖到 Applications 的快捷方式 + 简短说明
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/安装说明.txt" <<EOF
便携终端系统 v${VERSION}

怎么用：
  1. 把「便携终端系统」拖到右边的 Applications（应用程序）文件夹，或者直接双击它。
  2. 第一次打开会让你选时区，选好回车就进主菜单。
  3. 想放到桌面也能双击：把 App 拖到桌面就行。

数据放哪：
  ~/Library/Application Support/PortableTerminal
  （配置、聊天记录、导入的网站都在这里，升级 App 不会丢）

手机版：
  装 便携终端-v1.0.apk，在电脑主菜单 7「手机搜索页」拿公网网址填进 App。

Windows：
  双击 便携终端系统-v1.0.exe，不用装 Python。
EOF

# 7) 生成压缩 DMG
rm -f "$OUT"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO "$OUT" >/dev/null
codesign --verify --deep --strict "$APP"
echo "DMG: $OUT"
ls -lh "$OUT"
