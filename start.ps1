param([int]$Days=90,[int]$EventsPerDay=3000,[string]$Dataset='demo-v1')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
if (!(Test-Path .venv)) { py -3.13 -m venv .venv }
& ./.venv/Scripts/python -m pip install -r requirements.lock.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
docker compose up -d --wait
if ($LASTEXITCODE -ne 0) { throw 'Database startup failed' }
& ./.venv/Scripts/python -m app.pipeline --days $Days --events-per-day $EventsPerDay --dataset $Dataset
if ($LASTEXITCODE -ne 0) { throw 'Pipeline failed' }
& ./.venv/Scripts/python -m app.server
