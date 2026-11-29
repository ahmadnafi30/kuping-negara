param([int]$Duration = 180, [switch]$SkipLoad)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $pythonPath = Join-Path $PSScriptRoot '..\lk10\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Siapkan environment dan model LK-10 terlebih dahulu.' }
    & $pythonPath manage.py prepare
    if ($LASTEXITCODE -ne 0) { throw 'Persiapan model monitoring gagal.' }
    & $pythonPath manage.py up
    if ($LASTEXITCODE -ne 0) { throw 'Stack monitoring gagal dimulai.' }
    if (-not $SkipLoad) {
        & $pythonPath manage.py load --phase baseline --duration $Duration
        if ($LASTEXITCODE -ne 0) { throw 'Simulasi beban gagal.' }
        & $pythonPath manage.py verify
        if ($LASTEXITCODE -ne 0) { throw 'Verifikasi monitoring gagal.' }
    }
    Write-Host 'Grafana: http://localhost:3000/d/kuping-negara-lk11 | Prometheus: http://localhost:9090/targets'
    Write-Host 'Login Grafana: user admin, password tersedia di .env lokal.'
} finally { Pop-Location }
