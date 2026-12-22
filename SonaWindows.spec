# PyInstaller spec — بناء SonaWindows.exe (onefile, windowed)
import os

block_cipher = None
here = os.path.abspath(os.getcwd())

a = Analysis(
    ["app.py"],
    pathex=[here],
    binaries=[],
    datas=[("assets/icon.png", "assets")],
    hiddenimports=["mutagen.mp3", "mutagen.mp4", "mutagen.flac",
                   "mutagen.oggopus", "mutagen.oggvorbis", "mutagen.wave",
                   "mutagen.asf", "mutagen.aac", "mutagen.aiff"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
    name="SonaWindows",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/icon.ico",
)
