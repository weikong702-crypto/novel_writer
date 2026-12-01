@echo off
chcp 65001 >nul
setlocal EnableExtensions
title NovelWriter Launcher
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"

echo ==========================================
echo   小说工坊 NovelWriter 启动器
echo ==========================================
echo.

if not exist "%BACKEND%\venv\Scripts\python.exe" goto no_venv
if not exist "%FRONTEND%\node_modules" goto no_node_modules
if exist "%BACKEND%\.env" goto env_ok
echo [警告] 未找到 backend\.env，后端可能无法连接数据库。
echo.
:env_ok

rem 后端：5000 端口已监听则跳过
netstat -ano | findstr ":5000" | findstr "LISTENING" >nul
if not errorlevel 1 goto backend_running
echo [1/3] 启动后端 http://127.0.0.1:5000 ...
start "NovelWriter Backend" /D "%BACKEND%" cmd /k "venv\Scripts\python.exe run.py"
goto frontend_check

:backend_running
echo [提示] 5000 端口已被占用，跳过后端启动。

:frontend_check
rem 前端：5173 端口已监听则跳过
netstat -ano | findstr ":5173" | findstr "LISTENING" >nul
if not errorlevel 1 goto frontend_running
echo [2/3] 启动前端 http://127.0.0.1:5173 ...
timeout /t 4 /nobreak >nul 2>nul
if errorlevel 1 ping -n 4 127.0.0.1 >nul
start "NovelWriter Frontend" /D "%FRONTEND%" cmd /k "npm run dev -- --host 127.0.0.1"
goto wait_ready

:frontend_running
echo [提示] 5173 端口已被占用，跳过前端启动。

:wait_ready
echo [3/3] 等待服务就绪 ...
timeout /t 6 /nobreak >nul 2>nul
if errorlevel 1 ping -n 6 127.0.0.1 >nul
start "" "http://127.0.0.1:5173"

echo.
echo 启动完成。关闭对应命令行窗口即可停止服务。
echo 后端日志：NovelWriter Backend 窗口
echo 前端日志：NovelWriter Frontend 窗口
echo.
pause
exit /b 0

:no_venv
echo [错误] 未找到后端虚拟环境：%BACKEND%\venv
echo 请先按 INSTALL.md 创建虚拟环境并安装依赖。
echo.
pause
exit /b 1

:no_node_modules
echo [错误] 未找到前端依赖：%FRONTEND%\node_modules
echo 请先在 frontend 目录执行 npm install。
echo.
pause
exit /b 1
