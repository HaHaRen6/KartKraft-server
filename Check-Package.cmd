@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Check-Package.ps1"
set "kkCheckExitCode=%errorlevel%"
if not "%kkCheckExitCode%"=="0" pause
exit /b %kkCheckExitCode%
