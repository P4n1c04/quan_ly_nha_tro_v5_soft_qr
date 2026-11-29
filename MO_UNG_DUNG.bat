@echo off
setlocal
cd /d "%~dp0"
title Quan Ly Nha Tro

set "PYEXE="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PYEXE=py -3"
if not defined PYEXE (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE goto :no_python

if not exist ".venv\Scripts\python.exe" (
    echo Preparing the application for first use...
    %PYEXE% -m venv ".venv"
    if errorlevel 1 goto :error
)

".venv\Scripts\python.exe" -c "import customtkinter, reportlab" >nul 2>nul
if errorlevel 1 (
    echo Installing required components. This only happens on first use...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "requirements.txt"
    if errorlevel 1 goto :error
)

if exist "error_log.txt" del /q "error_log.txt" >nul 2>nul
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "launcher.py"
) else (
    start "" ".venv\Scripts\python.exe" "launcher.py"
)
exit /b 0

:no_python
echo.
echo =====================================================
echo PYTHON 3 WAS NOT FOUND
echo =====================================================
echo Install Python 3 and enable Add Python to PATH.
echo Then run this file again.
echo.
pause
exit /b 1

:error
echo.
echo =====================================================
echo THE APPLICATION COULD NOT START
echo =====================================================
echo Check your Internet connection and try again.
echo.
pause
exit /b 1
