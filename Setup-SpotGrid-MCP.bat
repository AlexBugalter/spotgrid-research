@echo off
setlocal
title Spot Grid MCP setup
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0scripts\Setup-SpotGrid-MCP.ps1"
set "taskExit=%errorlevel%"
echo.
if not "%taskExit%"=="0" echo Setup failed. Review the message above.
pause
exit /b %taskExit%
