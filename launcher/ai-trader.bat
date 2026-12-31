@echo off
rem Double-click to start; or: ai-trader.bat stop | restart | status
set ACTION=%1
if "%ACTION%"=="" set ACTION=start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher.ps1" %ACTION%
echo.
pause
