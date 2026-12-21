@echo off
rem Freefall Console for Windows - double-click to open the visual model config.
rem No key or task is stored by this launcher. Close the window to stop the console.
setlocal EnableExtensions
set "HERE=%~dp0"
set "ROOT=%HERE%.."
set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY="
if not defined PY (
  where python >nul 2>&1
  if errorlevel 1 (
    echo Python 3.11+ is required. Install it from python.org, or run:
    echo   uv venv .venv
    echo   uv pip install -p .venv\Scripts\python.exe -e .
    pause
    exit /b 1
  )
  set "PY=python"
)
title Freefall Console
echo Starting Freefall Console at http://127.0.0.1:8767/
echo API keys entered in the page stay in this process; nothing is written to disk.
echo Press Ctrl+C or close this window to stop the console.
echo.
"%PY%" "%HERE%freefall_console.py" --port 8767
pause
