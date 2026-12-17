# -*- mode: python ; coding: utf-8 -*-
# 天气测试版：天气资源外置（weather_layers 与 exe 同目录），启动快。
from PyInstaller.utils.hooks import collect_all

datas = [('fonts_sub', 'fonts_sub'), ('zodiac_icons.png', '.')]
binaries = []
hiddenimports = ['weather_layer', 'weather_net']
tmp_ret = collect_all('cnlunar')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['holiday_countdown.pyw'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='节_天气测试版',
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
    icon=['节.ico'],
)
