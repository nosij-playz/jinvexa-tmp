param(
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
    [string[]]$ArgsList = @()
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($ArgsList.Count -eq 1 -and $ArgsList[0].ToLower() -eq "help") {
    Write-Host @"
Jinvexa Stop Helper

Usage:
  .\stop.ps1              Stop all running containers (keeps containers & volumes for fast resume)
  .\stop.ps1 <svc...>     Stop ONLY the specified container(s) (e.g. .\stop.ps1 jinvexa)
  .\stop.ps1 down         Remove containers & network (preserves all persistent data volumes)
"@
    exit 0
}

if ($ArgsList.Count -eq 1 -and $ArgsList[0].ToLower() -eq "down") {
    Write-Host "Removing containers & network (data volumes preserved)..."
    docker compose down
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "Stack brought down cleanly."
    exit 0
}

if ($ArgsList.Count -gt 0) {
    Write-Host "Stopping service(s): $($ArgsList -join ', ')..."
    docker compose stop @ArgsList
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "Stopped: $($ArgsList -join ', ')"
} else {
    Write-Host "Stopping all Jinvexa containers (preserving containers & volumes)..."
    docker compose stop
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "All Jinvexa containers stopped."
}
