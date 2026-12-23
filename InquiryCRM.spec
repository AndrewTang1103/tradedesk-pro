# -*- mode: python ; coding: utf-8 -*-
# 外贸工作台 Pro v7.0.0 · 统一跨平台打包配置（Windows x64 .exe + macOS Apple Silicon / Universal2 .app）

import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

VERSION = "7.1.0"
_vf = Path("VERSION.json")
if _vf.exists():
    try:
        VERSION = str(json.loads(_vf.read_text(encoding="utf-8")).get("version") or VERSION)
    except Exception:
        pass

IS_MAC = sys.platform == 'darwin'
TARGET_ARCH = (os.environ.get('TARGET_ARCH') or '').strip() or None
MAC_ICON = 'build/logo.icns' if (IS_MAC and Path('build/logo.icns').exists()) else 'logo.ico'

# 仅打包 v7.0 有效运行资产（排除已淘汰的 25DWBXT-1.pdf 与历史数据/缓存目录）
datas = [
    ('web', 'web'),
    ('assets/26DWBXT-1.pdf', 'assets'),
    ('assets/duowei_logo.png', 'assets'),
    ('assets/app_icon_1024.png', 'assets'),
    ('assets/app_icon.svg', 'assets'),
    ('assets/renders', 'assets/renders'),
    ('logo.ico', '.'),
    ('tradedesk_app.ico', '.'),
    ('VERSION.json', '.'),
    ('capabilities.json', '.'),
    ('reply_templates.json', '.'),
]
binaries = []

hiddenimports = [
    'app', 'core', 'framework', 'accounts', 'backup', 'commercial', 'compose',
    'contract_doc', 'crm_m2', 'cust_clean', 'cust_intake', 'demo_data',
    'doc_tree', 'documents', 'earth', 'entity', 'filing', 'filing_extract',
    'geo', 'knowledge', 'mail_classifier', 'maildigest_api', 'migrate',
    'netfix', 'news_hub', 'notifier', 'office_online', 'office_preview', 'ops', 'packing',
    'panel_ui', 'parser', 'payment', 'payment_ai', 'preview', 'quotation',
    'quote_seed_data', 'quote_xlsx', 'rebar_truss_data', 'receivable', 'sea',
    'skills', 'skills_offline', 'sources', 'steel_estimate', 'storage',
    'today', 'todo', 'tracking', 'trash', 'updater', 'voice_asr', 'workspace', 'xlsx',
    'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFilter', 'PIL.ImageTk',
    'PIL.ImageFont', 'PIL.IcoImagePlugin', 'PIL.PngImagePlugin',
]

# pypdf + pypdfium2（矢量渲染 100 页 26DWBXT-1 图集 + pdfium.dll / libpdfium.dylib）
for pkg in ('pypdfium2', 'pypdfium2_raw'):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

for mod in ('pypdf', 'openpyxl'):
    try:
        hiddenimports += collect_submodules(mod)
    except Exception:
        pass

# 可选离线 OCR（存在则打包）
try:
    datas += collect_data_files('rapidocr', includes=['**/*.onnx', '**/*.yaml', '**/*.txt', '**/*.json'])
    hiddenimports += collect_submodules('rapidocr')
    binaries += collect_dynamic_libs('onnxruntime')
except Exception:
    pass

# Windows 系统托盘 + 跨平台原生 WebView 窗口（Edge WebView2 / macOS WKWebView）
if sys.platform == 'win32':
    hiddenimports += ['pystray', 'pystray._win32', 'pystray._util', 'pystray._util.win32']
    try:
        hiddenimports += collect_submodules('pystray')
    except Exception:
        pass
    for pkg in ('webview', 'clr_loader', 'pythonnet'):
        try:
            d, b, h = collect_all(pkg)
            datas += d
            binaries += b
            hiddenimports += h
        except Exception:
            pass
else:
    try:
        d, b, h = collect_all('webview')
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

for extra_mod in ('webview', 'bottle', 'proxy_tools'):
    hiddenimports.append(extra_mod)

a = Analysis(
    ['launcher.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=list(dict.fromkeys(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'pandas', 'pytest', 'sphinx', 'playwright'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

if IS_MAC:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='外贸工作台Pro',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=TARGET_ARCH,
        codesign_identity=None,
        entitlements_file=None,
        icon=[MAC_ICON],
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name='外贸工作台Pro_dist',
    )
    app = BUNDLE(
        coll,
        name='外贸工作台 Pro.app',
        icon=MAC_ICON,
        bundle_identifier='com.duowei.tradedesk.crm',
        info_plist={
            'CFBundleDisplayName': '外贸工作台 Pro',
            'CFBundleName': '外贸工作台 Pro',
            'CFBundleShortVersionString': VERSION,
            'CFBundleVersion': VERSION,
            'NSHighResolutionCapable': True,
            'LSMinimumSystemVersion': '12.0',
            'NSMicrophoneUsageDescription': '用于外贸工作台 Pro 文本框语音转文字输入',
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='外贸工作台',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=['tradedesk_app.ico'],
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='外贸工作台Pro',
    )
