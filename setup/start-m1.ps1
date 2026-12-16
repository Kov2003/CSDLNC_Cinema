<#
.SYNOPSIS
On M1: starts the system in three windows: the Ubuntu log (keeps Sentinel 1 running), the API, the web.

.DESCRIPTION
PostgreSQL A starts with Windows. Run this on demo day after M2, M3 and M4 are up;
closing a window stops that part.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\start-m1.ps1
#>
. (Join-Path $PSScriptRoot 'common.ps1')

$venvPython = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython) -or -not (Test-Path -LiteralPath (Join-Path $RepoRoot 'frontend\dist'))) {
    throw 'Run setup\M1.ps1 first.'
}

function Start-Window([string]$Title, [string]$Directory, [string]$Command) {
    $script = "`$Host.UI.RawUI.WindowTitle = '$Title'; $Command"
    Start-Process powershell.exe -WorkingDirectory $Directory `
        -ArgumentList "-NoExit -ExecutionPolicy Bypass -Command `"$script`""
}

Start-Window 'CinemaBooking - Ubuntu (Sentinel 1)' $RepoRoot "& '$PSScriptRoot\watch-redis.ps1'"
Start-Window 'CinemaBooking - API' $RepoRoot `
    "& '$venvPython' -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --root-path /api"
Start-Window 'CinemaBooking - Web' (Join-Path $RepoRoot 'frontend') "npx.cmd --yes $PnpmVersion serve"

$ip = Get-WindowsTailscaleIp
Write-Done "Started. Web: http://${ip}:8080  (check every node first: .venv\Scripts\python scripts\preflight.py)"
