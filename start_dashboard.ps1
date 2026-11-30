# Quant Trading Desk Control Center (Alpha v3.6) Startup Script for PowerShell
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host "          QUANT TRADING DESK CONTROL CENTER (ALPHA v3.6)" -ForegroundColor Cyan
Write-Host "     Dual-Market: Binance Futures 5-Coin + MT5 XAUUSD Portfolio" -ForegroundColor Cyan
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Kiem tra Virtual Environment
$pythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    Write-Host "[ERROR] Khong tim thay moi truong ao .venv tai $pythonExe!" -ForegroundColor Red
    Write-Host "Vui long chay: uv venv && uv pip install -e '.[dev,quant,mt5]'" -ForegroundColor Yellow
    exit 1
}

# 2. Build Frontend neu chua co web/dist
$distIndex = Join-Path $PSScriptRoot "web\dist\index.html"
if (-not (Test-Path $distIndex)) {
    Write-Host "[INFO] Dang build giao dien React Frontend (web/dist)..." -ForegroundColor Yellow
    Push-Location (Join-Path $PSScriptRoot "web")
    npm run build
    Pop-Location
}

Write-Host ""
Write-Host "[1/3] Khoi tao co so du lieu SQLite WAL Mode: data/trading_bot.db" -ForegroundColor Green
Write-Host "[2/3] Khoi dong FastAPI Backend va WebSocket Stream tai Port 8000" -ForegroundColor Green
Write-Host "[3/3] Khoi dong Paper Trading 24/7: Alpha v3.6 Dual-Market" -ForegroundColor Green
Write-Host ""
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host "  Giao dien Dashboard Trading Desk: http://localhost:8000" -ForegroundColor White
Write-Host "  Ma PIN bao mat mac dinh: 1234" -ForegroundColor White
Write-Host "=====================================================================" -ForegroundColor Cyan
Write-Host ""

# Mo trinh duyet
Start-Process "http://localhost:8000"

# Chay tien trinh chinh
& $pythonExe -m src.main_paper
