a = Analysis(['desktop_worker.py'], pathex=[], binaries=[], datas=[('data/signatures.json', 'data')],
    hiddenimports=[], hookspath=[], runtime_hooks=[],
    excludes=['pytest'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Artakalan.Engine', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=True, icon='Desktop/Assets/Artakalan.ico')
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Artakalan.Engine')
