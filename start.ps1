$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\Jinvexa\Dockerfile")) {
    Write-Host "Cloning Jinvexa Web UI repository into .\Jinvexa..."
    git clone https://github.com/ECHELONTECH-ORGANISATION/Jinvexa.git .\Jinvexa
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "Starting Jinvexa containers (vault, db, files, connectors, agents, app, jinvexa)..."
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`nWaiting for all containers to become healthy..."
foreach ($svc in @("vault", "db", "files", "connectors", "agents", "app", "jinvexa")) {
    $cid = (docker compose ps -q $svc).Trim()
    if (-not $cid) {
        Write-Error "Container for service '$svc' did not start."
        exit 1
    }
    $healthy = $false
    for ($i = 0; $i -lt 40; $i++) {
        $status = (docker inspect -f "{{.State.Health.Status}}" $cid 2>$null)
        if ($status -eq "healthy") {
            Write-Host "  [OK] $svc is healthy"
            $healthy = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $healthy) {
        Write-Warning "  [WARN] $svc did not report healthy in time."
    }
}

Write-Host ""
docker compose ps
Write-Host "`nOpen Jinvexa Web UI (Single Port):"
Write-Host "  http://localhost:3000"
Write-Host "`nTo launch the optional interactive CLI:"
Write-Host "  docker compose exec -it app python App/jinvexa/app.py"
