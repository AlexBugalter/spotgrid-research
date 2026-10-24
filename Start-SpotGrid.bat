@echo off
setlocal
title Spot Grid Research
pushd "%~dp0"
if errorlevel 1 (
    echo Cannot open the application folder.
    pause
    exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0Start-SpotGrid.ps1" %*
set "taskExit=%errorlevel%"
popd
if not "%taskExit%"=="0" (
    echo.
    echo Spot Grid stopped with exit code %taskExit%.
    echo Review the message above.
    pause
)
exit /b %taskExit%
