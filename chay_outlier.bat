@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" 1_outlier_finder.py %*
) else (
    py 1_outlier_finder.py %*
)
pause
