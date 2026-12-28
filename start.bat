@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   MechRadar - 机械硕士求职作战台 (武汉/广东/江苏)
echo ============================================
echo.
echo 启动本地服务: http://127.0.0.1:18080
echo 浏览器将自动打开；按 Ctrl+C 可停止服务。
echo.
start "" "http://127.0.0.1:18080"
python server.py 18080
pause
