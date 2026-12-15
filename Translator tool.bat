@echo off
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python not found. Install it from https://www.python.org/downloads/
  echo and tick "Add Python to PATH". Then run this file again.
  pause
  exit /b 1
)
%PY% -c "import zstandard" >nul 2>nul
if errorlevel 1 (
  echo Installing the zstandard module, please wait...
  %PY% -m pip install --user zstandard
  if errorlevel 1 (
    echo Could not install zstandard. Run manually: pip install zstandard
    pause
    exit /b 1
  )
)
%PY% start.py
if errorlevel 1 pause
