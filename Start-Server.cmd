@echo off
title AstraForge Convergence, server edition
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\container\start.ps1 %*
pause
