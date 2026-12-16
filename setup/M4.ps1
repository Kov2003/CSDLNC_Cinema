#Requires -RunAsAdministrator
<#
.SYNOPSIS
From scratch on M4: Redis Replica and Sentinel 3, inside Ubuntu WSL.

.DESCRIPTION
Installs Ubuntu 24.04 on WSL and Tailscale inside it, then the Redis services once the shared .env
is in the repository root. Run it again after any pause; finished steps are skipped.
Run it after M3 is ready, so the replica finds its primary.

.PARAMETER EnvFrom
Tailscale IP of M1 while it runs setup\share-env.ps1: downloads the shared .env.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\M4.ps1
powershell -ExecutionPolicy Bypass -File setup\M4.ps1 -EnvFrom 100.x.y.z
#>
param([string]$EnvFrom)
. (Join-Path $PSScriptRoot 'common.ps1')
Invoke-RedisMachine 'M4' $EnvFrom
