param(
    [string]$DatabasePath = (Join-Path $PSScriptRoot "..\backend\instance\absensi.db"),
    [string]$BackupDirectory = (Join-Path $PSScriptRoot "..\backups")
)

$ErrorActionPreference = "Stop"
$DatabasePath = (Resolve-Path $DatabasePath -ErrorAction Stop).Path
New-Item -ItemType Directory -Path $BackupDirectory -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backupPath = Join-Path $BackupDirectory "absensi-$stamp.db"

& python -c "import sqlite3,sys; source=sqlite3.connect(sys.argv[1]); target=sqlite3.connect(sys.argv[2]); source.backup(target); target.close(); source.close()" $DatabasePath $backupPath
if ($LASTEXITCODE -ne 0) {
    throw "Backup SQLite gagal dengan kode $LASTEXITCODE."
}

Write-Host "Backup berhasil: $backupPath"
