@echo off
TITLE Quant Trading Desk Control Center (Alpha v3.8)
COLOR 0B

echo =====================================================================
echo           QUANT TRADING DESK CONTROL CENTER (ALPHA v3.8)
echo      Dual-Market: Binance Futures 7-Coin + MT5 XAUUSD 50/50
echo =====================================================================
echo.

REM 1. Kiem tra Virtual Environment
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Khong tim thay moi truong ao .venv!
    echo Vui long chay: uv venv
    pause
    exit /b 1
)

REM 2. Tu dong build Frontend neu chua co web\dist
if not exist "web\dist\index.html" (
    echo [INFO] Dang build giao dien React Frontend web\dist
    pushd web
    call npm run build
    popd
)

echo.
echo [1/3] Khoi tao co so du lieu SQLite WAL Mode: data\trading_bot.db
echo [2/3] Khoi dong FastAPI Backend va WebSocket Stream tai Port 8000
echo [3/3] Khoi dong Paper Trading 24/7: Alpha v3.8 Dual-Market (50/50 Balance)
echo.
echo =====================================================================
echo   Giao dien Dashboard Trading Desk: http://localhost:8000
echo   Ma PIN bao mat mac dinh: 1234
echo =====================================================================
echo.

REM Mo trinh duyet
start "" "http://localhost:8000"

REM Chay tien trinh chinh cua Bot kem nhung Web Server
".venv\Scripts\python.exe" -m src.main_paper

pause
