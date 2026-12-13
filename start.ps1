$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Starting Jinvexa containers (vault, files, connectors, agents, app)..."
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`nWaiting for all containers to become healthy..."
foreach ($svc in @("vault", "files", "connectors", "agents", "app")) {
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
Write-Host "`nTo launch the interactive Jinvexa CLI:"
Write-Host "  docker compose exec -it app python App/jinvexa/app.py"
