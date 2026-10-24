$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskBundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$taskPython = $null
if (Test-Path -LiteralPath $taskBundled) { $taskPython = $taskBundled }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $taskPython = (Get-Command python).Source }
if (-not $taskPython) { throw 'Python 3.11+ is required.' }
& $taskPython -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ is required.' }
$taskVenv = Join-Path $taskRoot '.venv-mcp\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskVenv)) {
    & $taskPython -m venv (Join-Path $taskRoot '.venv-mcp')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the MCP environment.' }
}
& $taskVenv -m pip install -r (Join-Path $taskRoot 'requirements-mcp.txt')
if ($LASTEXITCODE -ne 0) { throw 'MCP dependency installation failed.' }
& $taskVenv (Join-Path $PSScriptRoot 'install_agent_access.py') --register-codex --install-skills
if ($LASTEXITCODE -ne 0) { throw 'MCP/skill registration failed. See the message above.' }
Write-Host 'Spot Grid MCP and skills are installed. Reconnect the spotgrid MCP server in Codex settings if needed.'
