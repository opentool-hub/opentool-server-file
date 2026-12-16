# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

datas = [
    ('src/opentool_server_file/file_tool.json', 'opentool_server_file'),
    ('licenses/THIRD_PARTY_NOTICES.md', 'licenses'),
]
binaries = []
import shutil
import sys

rg_binary = shutil.which('rg')
if sys.platform == 'darwin' and not rg_binary:
    raise SystemExit('ripgrep is required for macOS standalone builds')
if rg_binary:
    binaries.append((rg_binary, 'ripgrep_runtime'))
hiddenimports = ['recoll._recoll']
hiddenimports += collect_submodules('opentool_python')
tmp_ret = collect_all('recoll')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['src/entrypoint.py'],
    pathex=['src', 'vendor/recoll/src/python/recoll'],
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
    name='opentool-server-file',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
