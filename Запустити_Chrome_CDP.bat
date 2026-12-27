@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "from backend.agent.cdp_manager import launch_chrome_cdp; print(launch_chrome_cdp(9222))"
pause
