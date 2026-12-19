param(
    [Parameter(Position = 0)]
    [string]$Action = "up",

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Services = @()
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$AllServices = @("vault", "db", "files", "connectors", "agents", "app", "jinvexa")

function Show-Usage {
    Write-Host @"
Jinvexa Container Lifecycle Manager (targeted updates, zero unnecessary recreates)

Usage:
  .\start.ps1                      Start stack without rebuilding/recreating healthy containers
  .\start.ps1 up [svc...]          Start all or specific service(s)
  .\start.ps1 build [svc...]       Rebuild & update ONLY specified service(s) (--no-deps)
  .\start.ps1 restart [svc...]     Restart service(s) without rebuild/recreate (e.g. Vault change)
  .\start.ps1 recreate [svc...]    Force-recreate service(s) (e.g. docker-compose.yml change)
  .\start.ps1 status               Show container health & ports
  .\start.ps1 logs <svc>           Tail logs for a specific service
  .\start.ps1 help                 Show this guide

Common Scenarios:
  - Daily startup:            .\start.ps1
  - Updated Agents code:      .\start.ps1 build agents
  - Updated Connectors code:  .\start.ps1 build connectors
  - Updated App FastAPI:      .\start.ps1 build app
  - Updated Web UI:           .\start.ps1 build jinvexa
  - Updated Vault secrets:    .\start.ps1 restart connectors agents app
  - Changed Compose config:   .\start.ps1 recreate <service>

Services: $($AllServices -join ", ")
"@
}

function Wait-Healthy {
    param([string[]]$Targets)
    Write-Host "`nWaiting for target container(s) to become healthy..."
    foreach ($svc in $Targets) {
        $cid = (docker compose ps -q $svc 2>$null)
        if ($cid) { $cid = $cid.Trim() }
        if (-not $cid) {
            Write-Warning "  [WARN] Container for service '$svc' is not running."
            continue
        }
        $healthy = $false
        for ($i = 0; $i -lt 40; $i++) {
            $status = (docker inspect -f "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $cid 2>$null)
            if ($status -eq "healthy" -or $status -eq "running") {
                Write-Host "  [OK] $svc is $status"
                $healthy = $true
                break
            }
            Start-Sleep -Seconds 2
        }
        if (-not $healthy) {
            Write-Warning "  [WARN] $svc did not report healthy in time."
        }
    }
}

$needUi = ($Services.Count -eq 0 -or $Services -contains "jinvexa")
if ($needUi -and $Action -in @("up", "build", "recreate") -and -not (Test-Path ".\Jinvexa\Dockerfile")) {
    Write-Host "Cloning Jinvexa Web UI repository into .\Jinvexa..."
    git clone https://github.com/ECHELONTECH-ORGANISATION/Jinvexa.git .\Jinvexa
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Action.ToLower()) {
    "help" {
        Show-Usage
        exit 0
    }
    "status" {
        docker compose ps
        exit $LASTEXITCODE
    }
    "logs" {
        if ($Services.Count -eq 0) {
            docker compose logs -f --tail 100
        } else {
            docker compose logs -f --tail 100 @Services
        }
        exit $LASTEXITCODE
    }
    "up" {
        if ($Services.Count -gt 0) {
            Write-Host "Starting service(s): $($Services -join ', ')..."
            docker compose up -d @Services
            $targets = $Services
        } else {
            Write-Host "Starting Jinvexa stack (no rebuild/recreate of unchanged containers)..."
            docker compose up -d
            $targets = $AllServices
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Wait-Healthy -Targets $targets
    }
    "build" {
        if ($Services.Count -gt 0) {
            Write-Host "Rebuilding & updating ONLY: $($Services -join ', ')..."
            docker compose up -d --build --no-deps @Services
            $targets = $Services
        } else {
            Write-Host "Rebuilding & updating all services..."
            docker compose up -d --build
            $targets = $AllServices
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Wait-Healthy -Targets $targets
    }
    "restart" {
        if ($Services.Count -gt 0) {
            Write-Host "Restarting service(s) (no rebuild): $($Services -join ', ')..."
            docker compose restart @Services
            $targets = $Services
        } else {
            Write-Host "Restarting all services (no rebuild)..."
            docker compose restart
            $targets = $AllServices
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Wait-Healthy -Targets $targets
    }
    "recreate" {
        if ($Services.Count -gt 0) {
            Write-Host "Force-recreating ONLY: $($Services -join ', ')..."
            docker compose up -d --force-recreate --no-deps @Services
            $targets = $Services
        } else {
            Write-Host "Force-recreating all services..."
            docker compose up -d --force-recreate
            $targets = $AllServices
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Wait-Healthy -Targets $targets
    }
    default {
        # Treat bare service name(s) as shorthand for `up <svc...>`
        if ($AllServices -contains $Action.ToLower()) {
            $targets = @($Action.ToLower()) + $Services
            Write-Host "Starting service(s): $($targets -join ', ')..."
            docker compose up -d @targets
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            Wait-Healthy -Targets $targets
        } else {
            Write-Warning "Unknown action '$Action'."
            Show-Usage
            exit 1
        }
    }
}

Write-Host ""
docker compose ps
if ($Action -in @("up", "build", "recreate") -and $Services.Count -eq 0) {
    Write-Host "`nOpen Jinvexa Web UI (Single Port): http://localhost:3000"
    Write-Host "Optional CLI: docker compose exec -it app python App/jinvexa/app.py"
}
