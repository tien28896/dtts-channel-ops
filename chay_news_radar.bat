@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" 2_news_radar.py %*
) else (
    py 2_news_radar.py %*
)
pause
