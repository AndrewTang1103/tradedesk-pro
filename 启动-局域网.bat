@echo off
chcp 65001 >nul
title 外贸工作台 - 局域网模式
cd /d "%~dp0"
echo   本机免口令访问： http://127.0.0.1:8765/
echo   其他设备访问地址与访问口令见同目录下的「访问口令.txt」。
echo   首次启动会自动生成访问口令；同一 WiFi / 局域网下的手机、平板、电脑均可访问。
echo   如无法连接，请在 Windows 防火墙中允许 外贸工作台.exe 通过专用网络。
echo.
if exist "外贸工作台.exe" (
  start "" "外贸工作台.exe" --lan %*
  exit /b 0
)
echo   [提示] 未找到 外贸工作台.exe，改用 Python 源码方式启动。
where python >nul 2>nul
if errorlevel 1 (
  echo   [错误] 未找到 Python，请重新解压完整软件包。
  pause
  exit /b 1
)
python -X utf8 app.py --lan %*
