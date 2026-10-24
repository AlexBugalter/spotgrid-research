param([int]$Port = 8766, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Port must be between 1024 and 65535.' }
Set-Location -LiteralPath $PSScriptRoot
$taskUrl = "http://127.0.0.1:$Port"
try {
    $taskResponse = Invoke-WebRequest -Uri "$taskUrl/api/bootstrap" -UseBasicParsing -TimeoutSec 2
    $taskServerHeader = $taskResponse.Headers['Server'] -join ' '
    if ($taskServerHeader -notlike 'SpotGridLocal/*') { throw 'Unexpected local service.' }
    Write-Host "Spot Grid is already running: $taskUrl"
    if (-not $NoBrowser) { Start-Process $taskUrl }
    exit 0
} catch {
    # The bind below reports an occupied port instead of stopping another process.
}
$taskPython = $null
$taskBundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$taskCommand = Get-Command python -ErrorAction SilentlyContinue
$taskCandidates = @()
if (Test-Path -LiteralPath $taskBundled) { $taskCandidates += $taskBundled }
if ($taskCommand) { $taskCandidates += $taskCommand.Source }
foreach ($taskCandidate in $taskCandidates) {
    & $taskCandidate -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' 2>$null
    if ($LASTEXITCODE -eq 0) { $taskPython = $taskCandidate; break }
}
if (-not $taskPython) { throw 'Python 3.11+ is required. Install Python, then run this script again.' }
$env:PYTHONIOENCODING = 'utf-8'
Write-Host "Spot Grid: $taskUrl | Ctrl+C to stop"
$taskArguments = @('-m', 'app.server', '--port', "$Port")
if (-not $NoBrowser) { $taskArguments += '--open' }
& $taskPython @taskArguments
exit $LASTEXITCODE
