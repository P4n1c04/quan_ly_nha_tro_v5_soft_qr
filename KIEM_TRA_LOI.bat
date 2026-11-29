@echo off
setlocal
cd /d "%~dp0"
title Quan Ly Nha Tro - Debug
if not exist ".venv\Scripts\python.exe" (
    echo Please run MO_UNG_DUNG.bat once first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" "launcher.py"
echo.
echo Exit code: %errorlevel%
pause
