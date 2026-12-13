$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Stopping all Jinvexa containers..."
docker compose down
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "All Jinvexa containers stopped."
