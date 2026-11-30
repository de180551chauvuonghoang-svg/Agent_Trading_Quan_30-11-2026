# Quant Trading Desk - Live Hot-Reload Dev Mode (Alpha v3.8)
Write-Host "=====================================================================" -ForegroundColor Green
Write-Host "     QUANT TRADING DESK - LIVE HOT-RELOAD DEV MODE (ALPHA v3.8)" -ForegroundColor Green
Write-Host "    Sua code Web (web\src) hoac Bot (src\) -> Tu dong cap nhat ngay!" -ForegroundColor Green
Write-Host "=====================================================================" -ForegroundColor Green
Write-Host ""

$pythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    Write-Host "[ERROR] Khong tim thay moi truong ao .venv!" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path (Join-Path $PSScriptRoot "web\node_modules"))) {
    Write-Host "[INFO] Dang cai dat thu vien Frontend (npm install)..." -ForegroundColor Yellow
    Push-Location (Join-Path $PSScriptRoot "web")
    npm install
    Pop-Location
}

Write-Host "[1/2] Khoi dong Bot + FastAPI Backend (Auto-Reload khi sua file .py)" -ForegroundColor Cyan
Write-Host "[2/2] Khoi dong Vite HMR Dev Server tai http://localhost:5173" -ForegroundColor Cyan
Write-Host ""
Write-Host "=====================================================================" -ForegroundColor Green
Write-Host "  Giao dien Live Hot-Reload: http://localhost:5173" -ForegroundColor White
Write-Host "  Ma PIN bao mat mac dinh: 1234" -ForegroundColor White
Write-Host "  Luu y: Khong can chay lai script khi sua code!" -ForegroundColor Yellow
Write-Host "=====================================================================" -ForegroundColor Green
Write-Host ""

Start-Process "http://localhost:5173"

Push-Location (Join-Path $PSScriptRoot "web")
npm run dev
Pop-Location
