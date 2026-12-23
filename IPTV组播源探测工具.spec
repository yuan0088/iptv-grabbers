# -*- mode: python ; coding: utf-8 -*-
import os

a = Analysis(
    ['app/desktop.py'],
    pathex=['app'],
    binaries=[],
    datas=[('data/iptv_channels.json', 'data'), ('data/config.json', 'data')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.QtNetwork', 'PySide6.QtSvg', 'PySide6.QtOpenGL', 'PySide6.QtQuick', 'PySide6.QtQml', 'PySide6.Qt3DCore', 'PySide6.QtTest', 'tkinter', 'matplotlib', 'PIL'],
    noarchive=False,
    optimize=0,
)

# 瘦身：只剔除纯资源/插件文件（不删任何 DLL）——Qt 平台插件间可能依赖
# Qt6Network/Qt6Svg/opengl32sw，删 DLL 会导致窗口静默退出，已实测踩坑。
# 规则按小写文件名匹配。
_drop_parts = (
    'translations\\', 'translations/',  # 多语言 .qm，界面全中文硬编码
    'imageformats\\', 'imageformats/',  # 图片格式插件，不显示任何图片
    'opengl32sw.dll',                   # 软件 OpenGL 回退，纯 QWidget 不渲染 3D
    'platforms\\qdirect2d.dll', 'platforms\\qoffscreen.dll',
    'platforms\\qminimal.dll',          # 非 Windows 平台插件，qwindows 必须保留
    'iconengines\\qsvgicon.dll',        # 不加载 svg 图标
    'generic\\qtuiotouchplugin.dll',    # 触摸插件
    'styles\\qmodernwindowsstyle.dll',  # 现代风格插件，回退系统默认样式
)
# SSL 整套：程序只用 http:// 拉流（urllib），无 HTTPS。
# urllib.request 内部 try:import ssl/except ImportError，缺 _ssl 时 http 仍可用。
_drop_ssl_exact = (
    'libcrypto-3-x64.dll', 'libssl-3-x64.dll', '_ssl.pyd', '_hashlib.pyd',
)
def _keep(bin_item):
    low = bin_item[0].lower().replace('/', '\\')
    if any(p in low for p in _drop_parts):
        return False
    # SSL 项按文件名精确匹配，避免误伤 libcrypto 之外的同名前缀文件
    base = low.rsplit('\\', 1)[-1]
    if base in _drop_ssl_exact:
        return False
    return True

a.binaries = TOC([b for b in a.binaries if _keep(b)])
# translations / imageformats 实际由 hook 放进 a.datas，一并过滤
a.datas = TOC([b for b in a.datas if _keep(b)])

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='IPTV组播源探测工具',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
