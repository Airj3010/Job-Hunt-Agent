# The morning run, as the scheduled task calls it. It makes sure Docker and the database are up first,
# because at 08:00 (or right after the laptop wakes) Docker Desktop is often still starting.
# Manual test of the Docker/database part only:  powershell -ExecutionPolicy Bypass -File scripts\daily_run.ps1 -CheckOnly
param([switch]$CheckOnly)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"

function Write-Log($msg) { Write-Output ("[{0:yyyy-MM-dd HH:mm:ss}] {1}" -f (Get-Date), $msg) }

function Test-Docker {
    docker info --format "{{.ServerVersion}}" *> $null
    return $LASTEXITCODE -eq 0
}

Write-Log "Morning run starting."

# 1. Docker Desktop
if (-not (Test-Docker)) {
    $exe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (Test-Path $exe) {
        Write-Log "Docker is not running; starting Docker Desktop."
        Start-Process $exe
    }
    $deadline = (Get-Date).AddMinutes(5)
    while (-not (Test-Docker) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 10 }
    if (-not (Test-Docker)) { Write-Log "ERROR: Docker did not start within 5 minutes. Skipping today's run."; exit 1 }
}

# 2. The Postgres container (it restarts with Docker, but make sure)
docker compose up -d *> $null

# 3. Wait until the database accepts connections
$deadline = (Get-Date).AddMinutes(2)
do {
    & $python -c "from sqlalchemy import create_engine, text; from jobhunt.config import Settings; create_engine(Settings().database_url).connect().execute(text('select 1'))" *> $null
    $dbOk = $LASTEXITCODE -eq 0
    if (-not $dbOk) { Start-Sleep -Seconds 5 }
} while (-not $dbOk -and (Get-Date) -lt $deadline)
if (-not $dbOk) { Write-Log "ERROR: the database did not answer within 2 minutes. Skipping today's run."; exit 1 }
Write-Log "Docker and database are ready."

if ($CheckOnly) { exit 0 }

# 4. Find, score, rebuild reports\jobs.html
& $python -m jobhunt run-daily
Write-Log "Morning run finished (exit code $LASTEXITCODE)."
exit $LASTEXITCODE
