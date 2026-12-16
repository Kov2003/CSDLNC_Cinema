#Requires -RunAsAdministrator
<#
.SYNOPSIS
From scratch on M1: PostgreSQL A, Sentinel 1, the shared .env, the data on A and B, API and web.

.DESCRIPTION
Installs PostgreSQL 16, Python 3.12, Node.js, Ubuntu on WSL with Tailscale, creates the shared .env,
prepares node A and Sentinel 1, builds the API and web, then, once M2, M3 and M4 are ready,
creates the schema and demo data on both PostgreSQL nodes. Run it again after any pause;
finished steps are skipped and the data steps are safe to repeat.

.PARAMETER ProgrammeDays
How many days of showtimes to generate, starting today.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup\M1.ps1
#>
param([ValidateRange(1, 120)][int]$ProgrammeDays = 30)
. (Join-Path $PSScriptRoot 'common.ps1')

function Assert-Exit([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE). See the messages above." }
}

function Read-TailscaleAddress([string]$Prompt) {
    while ($true) {
        $value = (Read-Host "    $Prompt").Trim()
        if ($value -match '^100\.\d{1,3}\.\d{1,3}\.\d{1,3}$') { return $value }
        Write-Host '    A Tailscale address looks like 100.x.y.z.'
    }
}

Write-Step 'Tailscale on Windows'
$ip = Get-WindowsTailscaleIp
Write-Done "Windows Tailscale IP: $ip"

Install-Postgres

Write-Step 'Python 3.12 and Node.js'
$python = Find-Python312
if (-not $python) {
    Install-WingetPackage 'Python.Python.3.12'
    $python = Find-Python312
    if (-not $python) { throw 'Python 3.12 was installed but not found. Open a new PowerShell window and run this script again.' }
}
Write-Done "Python: $python"
$nodeVersion = Invoke-Quiet { node --version } | Select-Object -First 1
if (-not ($nodeVersion -match '^v(\d+)\.') -or [int]$Matches[1] -lt 22) {
    Install-WingetPackage 'OpenJS.NodeJS.LTS'
    $nodeVersion = Invoke-Quiet { node --version } | Select-Object -First 1
    if (-not $nodeVersion) { throw 'Node.js was installed but not found. Open a new PowerShell window and run this script again.' }
}
Write-Done "Node.js: $nodeVersion"

Install-Wsl
$wslIp = Install-WslTailscale 'cinema-m1-sentinel'

Write-Step 'Shared .env'
if (Test-Path -LiteralPath $EnvFile) {
    Write-Done "Using $EnvFile"
}
else {
    Write-Host '    Enter the addresses the other members sent you (each machine script prints its own).'
    $m2 = Read-TailscaleAddress 'M2 Windows Tailscale IP (M2_IP)'
    $m3 = Read-TailscaleAddress 'M3 Ubuntu Tailscale IP (M3_WSL_IP)'
    $m4 = Read-TailscaleAddress 'M4 Ubuntu Tailscale IP (M4_WSL_IP)'
    & $python (Join-Path $RepoRoot 'scripts\init_env.py') --output $EnvFile `
        --m1 $ip --m2 $m2 --m1-wsl $wslIp --m3-wsl $m3 --m4-wsl $m4 | Out-Host
    Assert-Exit 'scripts\init_env.py'
    Write-Host "    Give .env to M2, M3 and M4: run setup\share-env.ps1 in another window (it holds every password)." -ForegroundColor Yellow
}
Assert-EnvAddress 'M1_IP' $ip
Assert-EnvAddress 'M1_WSL_IP' $wslIp

Initialize-PostgresNode 'A'
Install-RedisNode 'M1'

Write-Step 'Python packages (.venv)'
$venvPython = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $python -m venv (Join-Path $RepoRoot '.venv')
    Assert-Exit 'python -m venv'
}
& $venvPython -m pip install --disable-pip-version-check -q -r (Join-Path $RepoRoot 'backend\requirements.txt')
Assert-Exit 'pip install'
Write-Done 'Backend dependencies installed.'

Write-Step 'Web frontend build'
Push-Location (Join-Path $RepoRoot 'frontend')
try {
    & npx.cmd --yes $PnpmVersion install --frozen-lockfile | Out-Host
    Assert-Exit 'pnpm install'
    & npx.cmd --yes $PnpmVersion run build | Out-Host
    Assert-Exit 'pnpm build'
}
finally { Pop-Location }

$ruleName = 'CinemaBooking Web'
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort 8080 -RemoteAddress 100.64.0.0/10 -Profile Any | Out-Null
Write-Done 'Firewall opens TCP 8080 for Tailscale addresses.'

Write-Step 'Checking all nodes (scripts\preflight.py)'
& $venvPython (Join-Path $RepoRoot 'scripts\preflight.py') --env-file $EnvFile | Out-Host
if ($LASTEXITCODE -ne 0) {
    Stop-Setup ('Some nodes are not ready yet (FAIL lines above): M2, M3 or M4 has not finished its setup ' +
        'script, or its window was closed.')
}

Write-Step 'Schema and demo data on PostgreSQL A and B'
$start = (Get-Date).ToString('yyyy-MM-dd')
$end = (Get-Date).AddDays($ProgrammeDays).ToString('yyyy-MM-dd')
$steps = @(
    @('scripts\db.py', 'migrate'),
    @('scripts\db.py', 'seed'),
    @('-m', 'scripts.programme', '--start', $start, '--end', $end),
    @('scripts\db.py', 'configure-fdw'),
    @('scripts\db.py', 'seed-demo-auth'),
    @('scripts\db.py', 'report', 'global', 'revenue')
)
Push-Location $RepoRoot
try {
    foreach ($step in $steps) {
        Write-Host "    python $($step -join ' ')"
        & $venvPython @step | Out-Host
        Assert-Exit "python $($step -join ' ')"
    }
}
finally { Pop-Location }

Write-Step 'M1 is ready'
Write-Done 'Start the system (API, web and the Ubuntu log window):'
Write-Done '    powershell -ExecutionPolicy Bypass -File setup\start-m1.ps1'
Write-Done "Web for every member: http://${ip}:8080"
Write-Done 'Demo accounts: admin@example.test / DEMO_ADMIN_PASSWORD, buyer@example.test / DEMO_CUSTOMER_PASSWORD (in .env).'
