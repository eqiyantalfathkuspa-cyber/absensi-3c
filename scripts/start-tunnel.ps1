param(
    [int]$Port = 5000
)

$ErrorActionPreference = "Stop"
$cloudflared = (Get-Command "cloudflared" -ErrorAction Stop).Source
Write-Host "Quick Tunnel memakai URL sementara; jangan mulai ulang tunnel saat sesi absensi berlangsung."
& $cloudflared "tunnel" "--url" "http://127.0.0.1:$Port"
if ($LASTEXITCODE -ne 0) {
    throw "cloudflared berhenti dengan kode $LASTEXITCODE."
}
