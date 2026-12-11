@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === 安装依赖 ===
python -m pip install -r requirements.txt
python -m pip install pyinstaller

echo === 打包单文件 exe ===
python -m PyInstaller ^
  --noconfirm --clean --onefile --windowed ^
  --name GunTracer ^
  --collect-all ttkbootstrap ^
  main.py

echo.
echo 产物: dist\GunTracer.exe
pause
