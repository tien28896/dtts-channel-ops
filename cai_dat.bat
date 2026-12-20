@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Cai dat moi truong rieng (.venv) cho Channel Ops ===
uv venv .venv 2>nul || py -m venv .venv
uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo === Hoan tat! ===
pause
