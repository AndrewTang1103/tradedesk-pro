#!/usr/bin/env bash
# ============================================================================
# 外贸工作台 Pro v7.0.0 · MacBook M 系列芯片（Apple Silicon arm64 / Universal2）打包脚本
# ----------------------------------------------------------------------------
# 用法（在 macOS 终端或双击「打包成独立DMG分发版.command」执行）：
#   chmod +x build_mac.sh
#   ./build_mac.sh              # 默认：本机原生架构（M1/M2/M3/M4 为 arm64）
#   ./build_mac.sh arm64        # 显式指定 Apple Silicon arm64
#   ./build_mac.sh universal2   # M 系列 + Intel 双架构通用版（需 universal2 Python）
#
# 产物：
#   dist/外贸工作台 Pro.app
#   dist/外贸工作台-Pro-v7.0.0-macOS-AppleSilicon-<arch>.dmg
#   dist/外贸工作台-Pro-v7.0.0-macOS-AppleSilicon-<arch>.zip
# ============================================================================
set -euo pipefail
cd "$(dirname "$0")"

ARCH="${1:-$(uname -m)}"
PY="${PYTHON:-}"
VERSION="$(python3 -c 'import json; print(json.load(open("VERSION.json", encoding="utf-8"))["version"])' 2>/dev/null || echo "7.1.0")"

if [ -z "$PY" ]; then
  for c in /opt/homebrew/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/local/bin/python3 /usr/bin/python3 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
      PY="$c"
      break
    fi
  done
fi

if [ -z "$PY" ]; then
  echo "[错误] 未找到 Python 3.9+。请安装 Python 3.12（https://www.python.org/downloads/macos/ 或 brew install python@3.12）。"
  exit 1
fi

echo "==> [1/6] 检查 Python 环境与芯片架构 (Target: ${ARCH})"
"$PY" - <<'PY'
import platform, sys
print("Python", sys.version.split()[0], sys.platform, platform.machine())
PY

echo "==> [2/6] 安装运行与 PyInstaller 打包依赖"
"$PY" -m pip install --upgrade pip -q || true
"$PY" -m pip install -r requirements.txt pyinstaller -q || \
  "$PY" -m pip install -r requirements.txt pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple -q

echo "==> [3/6] 清理旧产物并生成 macOS Retina 图标 (build/logo.icns)"
rm -rf build dist
mkdir -p build

ICONSET="build/logo.iconset"
mkdir -p "$ICONSET"
ICON_SRC="assets/app_icon_1024.png"
if [ ! -f "$ICON_SRC" ]; then
  ICON_SRC="web/logo.png"
fi
if [ -f "$ICON_SRC" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  sips -z 16 16     "$ICON_SRC" --out "${ICONSET}/icon_16x16.png"      >/dev/null
  sips -z 32 32     "$ICON_SRC" --out "${ICONSET}/icon_16x16@2x.png"   >/dev/null
  sips -z 32 32     "$ICON_SRC" --out "${ICONSET}/icon_32x32.png"      >/dev/null
  sips -z 64 64     "$ICON_SRC" --out "${ICONSET}/icon_32x32@2x.png"   >/dev/null
  sips -z 128 128   "$ICON_SRC" --out "${ICONSET}/icon_128x128.png"    >/dev/null
  sips -z 256 256   "$ICON_SRC" --out "${ICONSET}/icon_128x128@2x.png" >/dev/null
  sips -z 256 256   "$ICON_SRC" --out "${ICONSET}/icon_256x256.png"    >/dev/null
  sips -z 512 512   "$ICON_SRC" --out "${ICONSET}/icon_256x256@2x.png" >/dev/null
  sips -z 512 512   "$ICON_SRC" --out "${ICONSET}/icon_512x512.png"    >/dev/null
  sips -z 1024 1024 "$ICON_SRC" --out "${ICONSET}/icon_512x512@2x.png" >/dev/null
  iconutil -c icns "$ICONSET" -o "build/logo.icns" || true
fi

echo "==> [4/6] 使用 InquiryCRM.spec 构建外贸工作台 Pro.app (${ARCH})"
TARGET_ARCH="$ARCH" "$PY" -m PyInstaller InquiryCRM.spec --noconfirm --clean

APP="dist/外贸工作台 Pro.app"
if [ ! -d "$APP" ]; then
  echo "[错误] 未找到构建产物：$APP"
  exit 1
fi

echo "==> [5/6] 执行 Apple Silicon ad-hoc 深度签名与隔离属性清理"
xattr -cr "$APP" 2>/dev/null || true
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP"
fi

echo "==> [6/6] 生成 .dmg 拖拽安装包与 .zip 分发包"
ZIP_PATH="dist/外贸工作台-Pro-v${VERSION}-macOS-AppleSilicon-${ARCH}.zip"
DMG_PATH="dist/外贸工作台-Pro-v${VERSION}-macOS-AppleSilicon-${ARCH}.dmg"

( cd dist && ditto -c -k --sequesterRsrc --keepParent "外贸工作台 Pro.app" "$(basename "$ZIP_PATH")" ) || \
  ( cd dist && zip -qry "$(basename "$ZIP_PATH")" "外贸工作台 Pro.app" )

if command -v hdiutil >/dev/null 2>&1; then
  DMG_STAGE="build/dmg_stage"
  rm -rf "$DMG_STAGE"
  mkdir -p "$DMG_STAGE"
  cp -R "$APP" "$DMG_STAGE/"
  ln -s /Applications "$DMG_STAGE/Applications"
  hdiutil create -volname "外贸工作台 Pro v${VERSION}" \
    -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_PATH" >/dev/null
fi

echo
echo "构建完成："
echo "  App ：$APP"
[ -f "$DMG_PATH" ] && echo "  DMG ：$DMG_PATH"
echo "  ZIP ：$ZIP_PATH"
echo "提示：首次打开若被系统安全提示拦下，请在「系统设置 → 隐私与安全性」点击「仍要打开」，"
echo "      或执行：xattr -dr com.apple.quarantine '/Applications/外贸工作台 Pro.app'"
