@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul || (echo 没找到 python，请先安装 Python 3.10+ 并勾选 Add to PATH & pause & exit /b 1)
python -c "import cv2, numpy, PIL, ttkbootstrap" 2>nul
if errorlevel 1 (
    echo 缺少依赖，正在安装...
    python -m pip install -r requirements.txt || (echo 安装失败 & pause & exit /b 1)
)
python -m guntracer
if errorlevel 1 pause
