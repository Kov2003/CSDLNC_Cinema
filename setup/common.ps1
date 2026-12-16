# Shared helpers for setup\M1.ps1 .. M4.ps1. Dot-source it; do not run it directly.
# Every step checks what is already done, so a machine script can simply be run again
# after a pause (restart, Tailscale login, waiting for .env).

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$EnvFile = Join-Path $RepoRoot '.env'
$Distro = 'Ubuntu-24.04'
$PnpmVersion = 'pnpm@11.25.0'

function Write-Step([string]$Text) {
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Write-Done([string]$Text) { Write-Host "    $Text" -ForegroundColor Green }

# A planned pause: tell the person what to do, then end so they can run the script again.
function Stop-Setup([string]$Text) {
    Write-Host ''
    Write-Host $Text -ForegroundColor Yellow
    Write-Host 'Run the same command again when that is done.' -ForegroundColor Yellow
    exit 0
}

function Assert-Admin {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open PowerShell with "Run as Administrator" and run this script again.'
    }
}

# Windows PowerShell turns stderr of native programs into errors; run probes without that.
# A program that is not installed yet counts as a failed probe (exit code 127), not an error.
function Invoke-Quiet([scriptblock]$Block) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Block 2>$null }
    catch [System.Management.Automation.CommandNotFoundException] { $global:LASTEXITCODE = 127 }
    finally { $ErrorActionPreference = $previous }
}

function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
        [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Install-WingetPackage([string]$Id, [string]$Override) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw 'winget was not found. Install "App Installer" from the Microsoft Store, then run this script again.'
    }
    $wingetArgs = @('install', '--id', $Id, '--exact', '--silent', '--accept-source-agreements', '--accept-package-agreements')
    if ($Override) { $wingetArgs += @('--override', $Override) }
    & winget @wingetArgs | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "winget could not install $Id (exit code $LASTEXITCODE)." }
    Update-SessionPath
}

function Read-Secret([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

function Get-EnvValue([string]$Name) {
    if (-not (Test-Path -LiteralPath $EnvFile)) { return $null }
    foreach ($line in [IO.File]::ReadAllLines($EnvFile)) {
        if ($line -match "^\s*$Name=(.*)$") { return $Matches[1].Trim() }
    }
    $null
}

$EnvSharePort = 8765

# M1 serves .env with setup\share-env.ps1; the other machines fetch it with -EnvFrom <M1 IP>.
function Receive-SharedEnv([string]$From) {
    if ((Test-Path -LiteralPath $EnvFile) -or -not $From) { return }
    Write-Step "Downloading the shared .env from M1 ($From)"
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 -Uri "http://${From}:$EnvSharePort/.env" -OutFile $EnvFile
    }
    catch {
        Remove-Item -LiteralPath $EnvFile -Force -ErrorAction SilentlyContinue
        Stop-Setup "Could not download .env from $From. Ask the M1 owner to run setup\share-env.ps1 and keep it open."
    }
    Write-Done "Saved $EnvFile"
}

function Stop-ForEnv([string]$Line, [string]$Script) {
    Stop-Setup ("Send this line to the M1 owner:  $Line`n" +
        "When M1 runs setup\share-env.ps1, run:  powershell -ExecutionPolicy Bypass -File setup\$Script -EnvFrom <M1 IP>")
}

function Find-Python312 {
    $exe = Invoke-Quiet { py -3.12 -c 'import sys; print(sys.executable)' } | Select-Object -First 1
    if ($exe -and (Test-Path -LiteralPath $exe.Trim())) { return $exe.Trim() }
    foreach ($candidate in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", 'C:\Program Files\Python312\python.exe')) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
}

function Assert-EnvAddress([string]$Name, [string]$Actual) {
    $expected = Get-EnvValue $Name
    if ($expected -and $expected -ne $Actual) {
        Write-Host "    Warning: .env has $Name=$expected but this machine is $Actual. Ask M1 to fix .env." -ForegroundColor Yellow
    }
}

# --- Tailscale on Windows -----------------------------------------------------------------

function Get-WindowsTailscaleIp {
    $exe = (Get-Command tailscale -ErrorAction SilentlyContinue).Source
    if (-not $exe -and (Test-Path 'C:\Program Files\Tailscale\tailscale.exe')) { $exe = 'C:\Program Files\Tailscale\tailscale.exe' }
    if (-not $exe) { throw 'Tailscale for Windows is not installed. Install it from https://tailscale.com/download and sign in.' }
    $ip = Invoke-Quiet { & $exe ip -4 } | Select-Object -First 1
    if (-not $ip) { throw 'Tailscale on Windows is not connected. Open Tailscale, sign in, then run this script again.' }
    $ip.Trim()
}

# --- PostgreSQL ---------------------------------------------------------------------------

function Find-PostgresBin {
    Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin\psql.exe' -ErrorAction SilentlyContinue |
        Where-Object { $_.Directory.Parent.Name -match '^\d+$' -and [int]$_.Directory.Parent.Name -ge 16 } |
        Sort-Object { [int]$_.Directory.Parent.Name } -Descending |
        Select-Object -First 1 |
        ForEach-Object { $_.Directory.FullName }
}

function Install-Postgres {
    Write-Step 'PostgreSQL 16'
    $bin = Find-PostgresBin
    if ($bin) {
        Write-Done "Already installed: $bin"
        return
    }
    Write-Host '    Choose a password for the PostgreSQL superuser "postgres" and remember it.'
    while ($true) {
        $password = Read-Secret '    Password'
        if ($password -notmatch '^[A-Za-z0-9_-]{8,}$') {
            Write-Host '    Use at least 8 characters: letters, digits, "_" or "-".'
            continue
        }
        if ((Read-Secret '    Repeat password') -eq $password) { break }
        Write-Host '    The two passwords differ.'
    }
    Install-WingetPackage 'PostgreSQL.PostgreSQL.16' ("--mode unattended --unattendedmodeui none " +
        "--superpassword $password --serverport 5432 --disable-components stackbuilder")
    if (-not (Find-PostgresBin)) {
        throw ('PostgreSQL finished installing but psql.exe was not found. Install PostgreSQL 16 by hand from ' +
            'https://www.enterprisedb.com/downloads/postgres-postgresql-downloads and run this script again.')
    }
    # setup-node.ps1 reads it instead of asking again in this session.
    $env:PGPASSWORD = $password
    Write-Done "Installed: $(Find-PostgresBin)"
}

function Initialize-PostgresNode([ValidateSet('A', 'B')][string]$Node) {
    Write-Step "PostgreSQL node $Node (database, remote access, firewall)"
    & (Join-Path $RepoRoot 'infra\postgres\setup-node.ps1') -Node $Node -EnvFile $EnvFile
}

# --- Ubuntu WSL, with its own Tailscale and the Redis services ---------------------------------

function Test-WslCommand([string]$Command) {
    Invoke-Quiet { wsl.exe -d $Distro -u root --exec sh -c $Command } | Out-Null
    $LASTEXITCODE -eq 0
}

function Install-Wsl {
    Write-Step "Ubuntu on WSL ($Distro)"
    $env:WSL_UTF8 = '1'
    $distros = Invoke-Quiet { wsl.exe -l -q } | ForEach-Object { $_.Trim([char]0, ' ') }
    if ($distros -notcontains $Distro) {
        # Not piped: on a machine that already has WSL, Ubuntu asks for the Linux user right here.
        & wsl.exe --install -d $Distro
        Stop-Setup ("Ubuntu is being installed. If Windows asks to restart, restart. Then open " +
            "'Ubuntu 24.04' from the Start menu once and create the Linux user.")
    }
    if (-not (Test-WslCommand 'true')) {
        Stop-Setup "Ubuntu is installed but not ready. Open 'Ubuntu 24.04' from the Start menu and create the Linux user."
    }
    if (-not (Test-WslCommand 'test -d /run/systemd/system')) {
        & wsl.exe -d $Distro -u root --exec sh -c "printf '\n[boot]\nsystemd=true\n' >> /etc/wsl.conf"
        & wsl.exe --terminate $Distro | Out-Null
        $ready = $false
        foreach ($attempt in 1..10) {
            if (Test-WslCommand 'test -d /run/systemd/system') { $ready = $true; break }
            Start-Sleep -Seconds 2
        }
        if (-not $ready) { throw 'systemd did not start in Ubuntu. Run "wsl --shutdown", then run this script again.' }
    }
    Write-Done 'Ubuntu is ready, with systemd.'
}

function Get-WslTailscaleIp {
    $ip = Invoke-Quiet { wsl.exe -d $Distro -u root --exec tailscale ip -4 } | Select-Object -First 1
    if ($ip) { $ip.Trim() }
}

function Install-WslTailscale([string]$Hostname) {
    Write-Step 'Tailscale inside Ubuntu'
    if (-not (Test-WslCommand 'command -v tailscale')) {
        & wsl.exe -d $Distro -u root --exec sh -c 'curl -fsSL https://tailscale.com/install.sh | sh' | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Installing Tailscale inside Ubuntu failed.' }
    }
    $ip = Get-WslTailscaleIp
    if (-not $ip) {
        Write-Host '    Open the login link printed below and sign in with the account invited to the tailnet.'
        & wsl.exe -d $Distro -u root --exec tailscale up "--hostname=$Hostname" | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'tailscale up failed inside Ubuntu.' }
        $ip = Get-WslTailscaleIp
    }
    if (-not $ip) { throw 'Ubuntu has no Tailscale address yet. Run this script again.' }
    Write-Done "Ubuntu (WSL) Tailscale IP: $ip"
    $ip
}

function ConvertTo-WslPath([string]$Path) {
    $full = (Resolve-Path -LiteralPath $Path).Path
    '/mnt/' + $full.Substring(0, 1).ToLowerInvariant() + ($full.Substring(2) -replace '\\', '/')
}

function Install-RedisNode([ValidateSet('M1', 'M3', 'M4')][string]$Machine) {
    Write-Step "Redis services for $Machine (inside Ubuntu)"
    $installer = (ConvertTo-WslPath $RepoRoot) + '/infra/redis/install-node.sh'
    & wsl.exe -d $Distro -u root --exec sh $installer $Machine | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "infra/redis/install-node.sh $Machine failed. See the messages above." }
}

# M3 and M4 differ only in their role.
function Invoke-RedisMachine([ValidateSet('M3', 'M4')][string]$Machine, [string]$EnvFrom) {
    Assert-Admin
    Install-Wsl
    $ip = Install-WslTailscale ("cinema-$($Machine.ToLowerInvariant())-redis")
    Receive-SharedEnv $EnvFrom
    if (-not (Test-Path -LiteralPath $EnvFile)) { Stop-ForEnv "${Machine}_WSL_IP=$ip" "$Machine.ps1" }
    Assert-EnvAddress "${Machine}_WSL_IP" $ip
    Install-RedisNode $Machine
    Write-Step "$Machine is ready"
    Write-Done 'Keep the log window below open while the system runs: WSL stops when no window uses it.'
    & (Join-Path $PSScriptRoot 'watch-redis.ps1')
}
