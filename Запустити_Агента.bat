@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   VerdeList AI — Local Live Playwright Agent
echo ============================================
start "" http://127.0.0.1:8000
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
