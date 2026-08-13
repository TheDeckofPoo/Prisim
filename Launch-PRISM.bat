@echo off
title PRISM
cd /d "%~dp0"
powershell -ExecutionPolicy Bypass -File "%~dp0desktop\Launch-Electron.ps1" -App prism
if errorlevel 1 pause
