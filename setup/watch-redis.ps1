<#
.SYNOPSIS
Follows the Redis and Sentinel logs inside Ubuntu (M1, M3, M4).

.DESCRIPTION
WSL shuts Ubuntu down when no window uses it, which would stop Redis. Keep this window open
while the system runs; on demo day, running it is also how Ubuntu and its services start.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\watch-redis.ps1
#>
. (Join-Path $PSScriptRoot 'common.ps1')

Write-Host 'Following Redis logs. Leave this window open; Ctrl+C stops following.' -ForegroundColor Cyan
& wsl.exe -d $Distro -u root --exec journalctl -f -n 20 -u cinema-redis -u cinema-sentinel
