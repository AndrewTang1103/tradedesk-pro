@echo off
chcp 65001 >nul
title 外贸工作台 - 本机模式
cd /d "%~dp0"
if exist "外贸工作台.exe" (
  echo.
  echo   外贸工作台 正在启动（本机软件版）...
  echo   将显示控制面板并自动打开浏览器；关闭控制面板即停止服务。
  echo.
  start "" "外贸工作台.exe" %*
  exit /b 0
)
echo   [提示] 未找到 外贸工作台.exe，改用 Python 源码方式启动。
where python >nul 2>nul
if errorlevel 1 (
  echo   [错误] 未找到 Python，请重新解压完整软件包。
  pause
  exit /b 1
)
echo   本机访问： http://127.0.0.1:8765/
echo   数据目录： %~dp0data
echo   保持此窗口开启；关闭窗口或按 Ctrl+C 即停止服务。
python -X utf8 app.py %*
