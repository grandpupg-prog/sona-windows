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
                   "mutagen.asf", "mutagen.aac", "mutagen.aiff",
                   "yt_dlp", "yt_dlp.extractor"],
    hookspath=[],
    runtime_hooks=[],
    # تقليل الحجم: وحدات Qt اللي البرنامج ما بيستخدمهاش خالص
    excludes=["tkinter", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel",
              "PySide6.QtWebSockets", "PySide6.Qt3DCore",
              "PySide6.Qt3DRender", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtLocation",
              "PySide6.QtPositioning", "PySide6.QtSensors",
              "PySide6.QtSerialPort", "PySide6.QtBluetooth",
              "PySide6.QtNfc", "PySide6.QtRemoteObjects",
              "PySide6.QtScxml", "PySide6.QtStateMachine",
              "PySide6.QtTextToSpeech", "PySide6.QtPdf",
              "PySide6.QtPdfWidgets", "PySide6.QtQuick",
              "PySide6.QtQuickWidgets", "PySide6.QtQml",
              "PySide6.QtDesigner", "PySide6.QtHelp",
              "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtConcurrent",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
              "PySide6.QtPrintSupport", "PySide6.QtSvg",
              "PySide6.QtSvgWidgets", "PySide6.QtXml",
              "yt_dlp.extractor.lazy_extractors"],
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
