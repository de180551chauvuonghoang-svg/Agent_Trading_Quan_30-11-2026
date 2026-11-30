@echo off
TITLE Quant Trading Desk - LIVE HOT-RELOAD DEV MODE (Alpha v3.8)
COLOR 0A

echo =====================================================================
echo      QUANT TRADING DESK - LIVE HOT-RELOAD DEV MODE (ALPHA v3.8)
echo     Sua code Web (web\src) hoac Bot (src\) -> Tu dong cap nhat ngay!
echo =====================================================================
echo.

REM 1. Kiem tra Virtual Environment
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Khong tim thay moi truong ao .venv!
    echo Vui long chay: uv venv
    pause
    exit /b 1
)

REM 2. Kiem tra node_modules
if not exist "web\node_modules" (
    echo [INFO] Dang cai dat thu vien Frontend (npm install)
    pushd web
    call npm install
    popd
)

echo [1/2] Khoi dong Bot + FastAPI Backend (Auto-Reload khi sua file .py)
echo [2/2] Khoi dong Vite HMR Dev Server tai http://localhost:5173
echo.
echo =====================================================================
echo   Giao dien Live Hot-Reload: http://localhost:5173
echo   Ma PIN bao mat mac dinh: 1234
echo   Luu y: Khong can chay lai file .bat khi sua code!
echo =====================================================================
echo.

REM Mo trinh duyet tai cong Vite HMR 5173
start "" "http://localhost:5173"

REM Chay song song Bot Auto-Reload va Vite HMR
pushd web
call npm run dev
popd

pause
