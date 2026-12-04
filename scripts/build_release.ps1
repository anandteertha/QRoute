# Build the optimized qroute CLI used by the Python rust backend.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
cargo build -p qroute-cli --release
$bin = Join-Path (Get-Location) "target\release\qroute.exe"
if (-not (Test-Path $bin)) {
    $bin = Join-Path (Get-Location) "target\release\qroute"
}
Write-Host "Built $bin"
Write-Host "Optional: `$env:QROUTE_BIN = '$bin'"
