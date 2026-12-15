#Requires -RunAsAdministrator
<#
.SYNOPSIS
Prepares a native Windows PostgreSQL 16+ server as CinemaBooking node A (M1) or B (M2).

.DESCRIPTION
Run once in an elevated PowerShell on the machine that hosts the node. The script is
safe to run again. It
  1. creates the superuser cinema_admin and the UTF8 branch database from .env,
  2. sets listen_addresses = '*',
  3. lets the tailnet reach the branch database in pg_hba.conf (managed block),
  4. restarts PostgreSQL and opens the PostgreSQL port in Windows Firewall
     for Tailscale addresses only.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File infra\postgres\setup-node.ps1 -Node B
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet('A', 'B')][string]$Node,
    [string]$EnvFile = (Join-Path $PSScriptRoot '..\..\.env'),
    [string]$AllowFrom = '100.64.0.0/10',
    [string]$Superuser = 'postgres',
    [string]$PgBin
)

$ErrorActionPreference = 'Stop'
$Defaults = @{ A = 'cinema_can_tho'; B = 'cinema_hcm' }
$BeginMarker = '# BEGIN cinemabooking (managed by infra/postgres/setup-node.ps1)'
$EndMarker = '# END cinemabooking'

function Read-DotEnv([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "Missing $Path. Copy the shared .env into the repository root first." }
    $values = @{}
    foreach ($line in [IO.File]::ReadAllLines((Resolve-Path -LiteralPath $Path))) {
        if ($line -match '^\s*([A-Z0-9_]+)=(.*)$') { $values[$Matches[1]] = $Matches[2].Trim() }
    }
    $values
}

function Get-Setting($Settings, [string]$Name, [string]$Default) {
    $value = $Settings[$Name]
    if ([string]::IsNullOrEmpty($value)) { $value = $Default }
    if ([string]::IsNullOrEmpty($value)) { throw "Set $Name in $EnvFile." }
    $value
}

function Find-Psql {
    if ($PgBin) { $candidate = Join-Path $PgBin 'psql.exe' }
    else {
        $candidate = Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin\psql.exe' -ErrorAction SilentlyContinue |
            Where-Object { $_.Directory.Parent.Name -match '^\d+$' } |
            Sort-Object { [int]$_.Directory.Parent.Name } -Descending |
            Select-Object -First 1 -ExpandProperty FullName
    }
    if (-not $candidate -or -not (Test-Path -LiteralPath $candidate)) {
        throw 'psql.exe not found. Install PostgreSQL 16 (EDB installer) or pass -PgBin "C:\...\bin".'
    }
    $candidate
}

function Invoke-Psql([string[]]$Arguments) {
    $output = & $script:Psql -X -w -v ON_ERROR_STOP=1 -h 127.0.0.1 -p $script:Port -U $Superuser -d postgres @Arguments
    if ($LASTEXITCODE -ne 0) { throw "psql exited with code $LASTEXITCODE." }
    $output
}

if ($AllowFrom -notmatch '^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$') { throw "-AllowFrom must be an IPv4 CIDR such as 100.64.0.0/10." }

$settings = Read-DotEnv $EnvFile
$database = Get-Setting $settings "POSTGRES_${Node}_DB" $Defaults[$Node]
$adminUser = Get-Setting $settings "POSTGRES_${Node}_USER" 'cinema_admin'
$adminPassword = Get-Setting $settings "POSTGRES_${Node}_PASSWORD" ''
$script:Port = Get-Setting $settings "POSTGRES_${Node}_HOST_PORT" '5432'
$script:Psql = Find-Psql
Write-Host "Using $script:Psql, port $script:Port, database $database"

$previousPassword = $env:PGPASSWORD
try {
    if (-not $env:PGPASSWORD) {
        $secure = Read-Host "Password of the '$Superuser' superuser chosen in the PostgreSQL installer" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    }

    $versionNum = [int](Invoke-Psql @('-Atc', 'SHOW server_version_num'))
    if ($versionNum -lt 160000) { throw "PostgreSQL 16 or newer is required (found $versionNum)." }
    $major = [int][math]::Floor($versionNum / 10000)

    # 1. Admin role and UTF8 database. The password travels through the environment, not argv.
    $sqlFile = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($sqlFile, @'
\getenv admin_password CINEMA_ADMIN_PASSWORD
SELECT format('CREATE ROLE %I', :'admin_user')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'admin_user') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN SUPERUSER PASSWORD %L', :'admin_user', :'admin_password') \gexec
SELECT format('CREATE DATABASE %I OWNER %I TEMPLATE template0 ENCODING %L LOCALE %L',
              :'db_name', :'admin_user', 'UTF8', 'C')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db_name') \gexec
ALTER SYSTEM SET listen_addresses = '*';
'@)
        $env:CINEMA_ADMIN_PASSWORD = $adminPassword
        Invoke-Psql @('-q', '-v', "admin_user=$adminUser", '-v', "db_name=$database", '-f', $sqlFile) | Out-Null
    }
    finally {
        Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue
        Remove-Item Env:\CINEMA_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    }
    $encoding = Invoke-Psql @('-Atc', "SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = '$database'")
    if ($encoding -ne 'UTF8') {
        throw "Database $database uses $encoding. Drop it (DROP DATABASE $database;) and run this script again."
    }
    Write-Host "Role $adminUser and database $database (UTF8) are ready."

    # 2. pg_hba.conf: replace the managed block, keep everything else.
    $hbaFile = [string](Invoke-Psql @('-Atc', 'SHOW hba_file'))
    if (-not (Test-Path -LiteralPath "$hbaFile.cinemabooking.bak")) {
        Copy-Item -LiteralPath $hbaFile -Destination "$hbaFile.cinemabooking.bak"
    }
    $kept = New-Object System.Collections.Generic.List[string]
    $inBlock = $false
    foreach ($line in [IO.File]::ReadAllLines($hbaFile)) {
        if ($line -eq $BeginMarker) { $inBlock = $true; continue }
        if ($line -eq $EndMarker) { $inBlock = $false; continue }
        if (-not $inBlock) { $kept.Add($line) }
    }
    $kept.Add($BeginMarker)
    $kept.Add("host    $database    all    $AllowFrom    scram-sha-256")
    $kept.Add($EndMarker)
    [IO.File]::WriteAllLines($hbaFile, $kept.ToArray())
    Write-Host "pg_hba.conf allows $AllowFrom to reach $database ($hbaFile)."

    # 3. Restart so listen_addresses takes effect.
    $service = Get-Service -Name "postgresql*$major*" | Select-Object -First 1
    if (-not $service) { throw "No Windows service for PostgreSQL $major found. Restart PostgreSQL manually." }
    Write-Host "Restarting service $($service.Name)..."
    Restart-Service -Name $service.Name -Force
    $deadline = (Get-Date).AddSeconds(30)
    while ($true) {
        # Windows PowerShell turns redirected stderr into errors, which 'Stop' would make fatal.
        $ErrorActionPreference = 'Continue'
        & $script:Psql -X -w -h 127.0.0.1 -p $script:Port -U $Superuser -d postgres -Atc 'SELECT 1' 2>$null | Out-Null
        $ready = $LASTEXITCODE -eq 0
        $ErrorActionPreference = 'Stop'
        if ($ready) { break }
        if ((Get-Date) -gt $deadline) { throw 'PostgreSQL did not come back within 30 seconds. Check the server log.' }
        Start-Sleep -Seconds 1
    }
    $listen = Invoke-Psql @('-Atc', 'SHOW listen_addresses')
    Write-Host "PostgreSQL listens on '$listen'."
}
finally {
    $env:PGPASSWORD = $previousPassword
}

# 4. Windows Firewall: only Tailscale addresses reach PostgreSQL.
$ruleName = "CinemaBooking PostgreSQL $Node"
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort $script:Port -RemoteAddress $AllowFrom -Profile Any | Out-Null
Write-Host "Firewall rule '$ruleName' opens TCP $script:Port for $AllowFrom."

$tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
if ($tailscale) {
    $ip = & $tailscale.Source ip -4
    Write-Host "Node $Node is ready at ${ip}:$script:Port. From another machine: Test-NetConnection $ip -Port $script:Port"
}
else {
    Write-Host "Node $Node is ready on port $script:Port."
}
