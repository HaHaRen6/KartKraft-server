@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Open-NetMonitor.ps1" -Client
if errorlevel 1 pause
