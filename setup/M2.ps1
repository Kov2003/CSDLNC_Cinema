#Requires -RunAsAdministrator
<#
.SYNOPSIS
From scratch on M2: PostgreSQL B (branch TP. HCM).

.DESCRIPTION
Installs PostgreSQL 16, then prepares it as node B once the shared .env is in the repository root.
Run it again after any pause; finished steps are skipped.

.PARAMETER EnvFrom
Tailscale IP of M1 while it runs setup\share-env.ps1: downloads the shared .env.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\M2.ps1
powershell -ExecutionPolicy Bypass -File setup\M2.ps1 -EnvFrom 100.x.y.z
#>
param([string]$EnvFrom)
. (Join-Path $PSScriptRoot 'common.ps1')

Write-Step 'Tailscale on Windows'
$ip = Get-WindowsTailscaleIp
Write-Done "Windows Tailscale IP: $ip"

Install-Postgres

Receive-SharedEnv $EnvFrom
if (-not (Test-Path -LiteralPath $EnvFile)) { Stop-ForEnv "M2_IP=$ip" 'M2.ps1' }
Assert-EnvAddress 'M2_IP' $ip
Initialize-PostgresNode 'B'

Write-Step 'M2 is ready'
Write-Done 'PostgreSQL starts with Windows. Keep the machine on and Tailscale connected.'
Write-Done "To simulate losing node B in the demo:  Stop-Service postgresql-x64-16   (Start-Service to bring it back)"
