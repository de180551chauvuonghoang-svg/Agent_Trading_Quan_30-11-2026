@echo off
TITLE Quant Trading Desk Control Center (Alpha v3.6)
COLOR 0B

echo =====================================================================
echo           QUANT TRADING DESK CONTROL CENTER (ALPHA v3.6)
echo      Dual-Market: Binance Futures 5-Coin + MT5 XAUUSD Portfolio
echo =====================================================================
echo.

:: 1. Kiem tra Virtual Environment
IF EXIST ".venv\Scripts\python.exe" GOTO CHECK_FRONTEND
echo [ERROR] Khong tim thay moi truong ao .venv!
echo Vui long chay: uv venv
pause
exit /b 1

:CHECK_FRONTEND
:: 2. Tu dong build Frontend neu chua co thu muc web\dist
IF EXIST "web\dist\index.html" GOTO START_SERVICES
echo [INFO] Dang build giao dien React Frontend web/dist...
pushd web
call npm run build
popd

:START_SERVICES
echo.
echo [1/3] Khoi tao co so du lieu SQLite WAL Mode: data/trading_bot.db
echo [2/3] Khoi dong FastAPI Backend va WebSocket Stream tai Port 8000
echo [3/3] Khoi dong Paper Trading 24/7: Alpha v3.6 Dual-Market
echo.
echo =====================================================================
echo   Giao dien Dashboard Trading Desk: http://localhost:8000
echo   Ma PIN bao mat mac dinh: 1234
echo =====================================================================
echo.

:: Mo trinh duyet
start "" "http://localhost:8000"

:: Chay tien trinh chinh cua Bot kem nhung Web Server
".venv\Scripts\python.exe" -m src.main_paper

pause
