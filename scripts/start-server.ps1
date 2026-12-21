param(
    [int]$Port = 5000
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$backendPath = Join-Path $projectRoot "backend"
$localWaitress = Join-Path $projectRoot ".venv\Scripts\waitress-serve.exe"

if (Test-Path $localWaitress) {
    $waitress = $localWaitress
} else {
    $waitress = (Get-Command "waitress-serve" -ErrorAction Stop).Source
}

Set-Location $backendPath
& $waitress "--listen=127.0.0.1:$Port" "app:app"
if ($LASTEXITCODE -ne 0) {
    throw "Waitress berhenti dengan kode $LASTEXITCODE."
}
