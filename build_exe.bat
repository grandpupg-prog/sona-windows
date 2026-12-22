@echo off
rem بناء SonaWindows.exe محلياً على ويندوز
py -3.12 tools\restore_assets.py
py -3.12 -m pip install -r requirements.txt pyinstaller
py -3.12 -m PyInstaller --noconfirm SonaWindows.spec
echo.
echo الناتج: dist\SonaWindows.exe
pause
