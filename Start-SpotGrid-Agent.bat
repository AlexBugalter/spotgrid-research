@echo off
setlocal
cd /d "%~dp0"
echo SpotGrid compute agent - separate from the main application.
echo Copy the same app source version onto each LAN computer first.
echo.
set "AGENT_PYTHON=python"
if exist "C:\Python314\python.exe" set "AGENT_PYTHON=C:\Python314\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "AGENT_PYTHON=%~dp0.venv\Scripts\python.exe"
set "AGENT_HOST=127.0.0.1"
set /p "AGENT_HOST=This PC private IPv4 address from ipconfig [127.0.0.1]: "
set "AGENT_PORT=8770"
set /p "AGENT_PORT=Agent TCP port [8770]: "
set "AGENT_WORKERS=2"
set /p "AGENT_WORKERS=Worker processes, 1..61 [2]: "
echo.
echo First run creates a private connection secret and a self-signed TLS certificate.
echo Secret file: %~dp0data\compute-agent\token.txt
echo Certificate SHA-256 is printed below. Copy it to the coordinator Agents form.
echo Allow inbound TCP %AGENT_PORT% only from the coordinator PC in Windows Firewall.
echo Keep this console open while the agent works. Ctrl+C stops it.
echo.
"%AGENT_PYTHON%" -m app.compute_agent --host "%AGENT_HOST%" --port "%AGENT_PORT%" --workers "%AGENT_WORKERS%" --root "%~dp0data\compute-agent" --init-tls
if errorlevel 1 echo Agent startup failed. Read the error above and docs\COMPUTE_AGENTS.md.
pause
