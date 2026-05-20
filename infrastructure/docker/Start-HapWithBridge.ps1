# Start the HumynX stack: host desktop bridge (for containers -> host) + compose up (Docker or Podman).
# Optional: $env:HAP_CONTAINER_RUNTIME = "podman" (default: docker)
# Run from anywhere:  pwsh -File path\to\Start-HapWithBridge.ps1
$ErrorActionPreference = "Stop"
$Here = $PSScriptRoot
$RepoRoot = (Resolve-Path (Join-Path $Here "..\..")).Path
Set-Location $RepoRoot

$Runtime = if ($env:HAP_CONTAINER_RUNTIME) { $env:HAP_CONTAINER_RUNTIME } else { "docker" }

if (-not (Get-Command $Runtime -ErrorAction SilentlyContinue)) {
    Write-Error "$Runtime not found on PATH (set HAP_CONTAINER_RUNTIME if not using docker)"
}
& $Runtime compose version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Compose v2 required ($Runtime compose version)"
}

$EnvFile = Join-Path $RepoRoot "infrastructure/docker/.env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Write-Error "infrastructure/docker/.env missing — add and configure it before running this script (see infrastructure/docker/.env.example)"
}

if ($env:HAP_SKIP_DESKTOP_BRIDGE -eq "1") {
    Write-Host "Start-HapWithBridge: skipping desktop bridge (HAP_SKIP_DESKTOP_BRIDGE=1)"
} else {
    Write-Host "Start-HapWithBridge: pip install desktop-bridge requirements..."
    python -m pip install -q -r (Join-Path $RepoRoot "contrib/desktop-bridge/requirements.txt")

    python (Join-Path $RepoRoot "scripts/ensure_desktop_bridge.py") `
        --env-file $EnvFile `
        --prefer-docker-reachable
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

& $Runtime compose -f (Join-Path $RepoRoot "docker-compose.yml") --env-file $EnvFile up -d
