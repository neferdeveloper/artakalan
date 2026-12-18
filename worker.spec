import sys
from pathlib import Path

sys.path.insert(0, SPECPATH)
from release_notices import wheel_notices

a = Analysis(['desktop_worker.py'], pathex=[], binaries=[], datas=[('data/signatures.json', 'data')],
    hiddenimports=[], hookspath=[], runtime_hooks=[],
    excludes=['pytest'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Artakalan.Engine', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=True, icon='Desktop/Assets/Artakalan.ico')
notices = wheel_notices((a.pure, a.binaries, a.datas))
coll = COLLECT(exe, a.binaries, a.datas + [(f'{dest}/{Path(src).name}', src, 'DATA') for src, dest in notices], strip=False, upx=False, name='Artakalan.Engine')
