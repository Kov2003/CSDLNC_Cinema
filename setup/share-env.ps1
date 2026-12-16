#Requires -RunAsAdministrator
<#
.SYNOPSIS
On M1: lets M2, M3 and M4 download the shared .env over Tailscale until you press Ctrl+C.

.DESCRIPTION
Serves a copy of .env, and nothing else, on the Windows Tailscale address of M1. The firewall rule
admits Tailscale addresses only and is removed when the script stops. .env holds every password,
so stop the script as soon as the three machines have it.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\share-env.ps1
#>
. (Join-Path $PSScriptRoot 'common.ps1')

if (-not (Test-Path -LiteralPath $EnvFile)) { throw 'There is no .env yet. Run setup\M1.ps1 first.' }
$ip = Get-WindowsTailscaleIp
$python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = Find-Python312 }
if (-not $python) { throw 'Python 3.12 is missing. Run setup\M1.ps1 first.' }

$shareDir = Join-Path ([IO.Path]::GetTempPath()) ('cinema-env-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $shareDir | Out-Null
Copy-Item -LiteralPath $EnvFile -Destination (Join-Path $shareDir '.env')
$ruleName = 'CinemaBooking share .env'
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort $EnvSharePort -RemoteAddress 100.64.0.0/10 -Profile Any | Out-Null

Write-Step 'Sharing .env'
Write-Done 'On each machine, run its script with -EnvFrom, for example:'
Write-Done "    powershell -ExecutionPolicy Bypass -File setup\M2.ps1 -EnvFrom $ip"
Write-Done 'Each download appears below. Press Ctrl+C when M2, M3 and M4 have it.'
try {
    & $python -m http.server $EnvSharePort --bind $ip --directory $shareDir
}
finally {
    Remove-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $shareDir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host 'Stopped sharing .env.'
}
