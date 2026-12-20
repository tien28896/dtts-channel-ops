@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" 3_youtube_uploader.py %*
) else (
    py 3_youtube_uploader.py %*
)
pause
