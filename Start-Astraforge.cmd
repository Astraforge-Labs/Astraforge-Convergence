@echo off
title AstraForge Convergence
cd /d "%~dp0"
set "PY=py -3"
%PY% --version >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 (
  echo AstraForge needs Python 3.11 or newer.
  echo Install it from https://www.python.org/downloads/windows/ and run this file again.
  pause
  exit /b 1
)
%PY% -m astraforge %*
if errorlevel 1 pause
