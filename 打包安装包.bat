@echo off
chcp 65001 >nul
title 外贸工作台 Pro - 商业发行版与安装包制作
cd /d "%~dp0"
echo.
echo   [1/3] 正在检查并生成独立单文件程序：外贸工作台.exe ...
where python >nul 2>nul
if errorlevel 1 (
  echo   [错误] 未检测到 Python 3.9+，请先安装并加入 PATH。
  pause
  exit /b 1
)
python -m py_compile commercial.py sea.py accounts.py app.py core.py tools\keygen.py
if errorlevel 1 (
  echo   [错误] Python 语法检查失败。
  pause
  exit /b 1
)
python -m PyInstaller --noconfirm --clean InquiryCRM.spec
if errorlevel 1 (
  echo   [错误] PyInstaller 打包失败。
  pause
  exit /b 1
)
if exist "dist\InquiryCRM.exe" (
  copy /y "dist\InquiryCRM.exe" "外贸工作台.exe" >nul
)

echo.
echo   [2/3] 正在导出绿色商业分发目录：dist\外贸工作台Pro_商业版 ...
set "DISTDIR=dist\外贸工作台Pro_商业版"
if exist "%DISTDIR%" rmdir /s /q "%DISTDIR%"
mkdir "%DISTDIR%"
copy /y "外贸工作台.exe" "%DISTDIR%\" >nul
copy /y "config.json" "%DISTDIR%\" >nul
copy /y "logo.ico" "%DISTDIR%\" >nul
copy /y "capabilities.json" "%DISTDIR%\" >nul
copy /y "reply_templates.json" "%DISTDIR%\" >nul
xcopy /e /i /q /y "web" "%DISTDIR%\web" >nul
xcopy /e /i /q /y "assets" "%DISTDIR%\assets" >nul
mkdir "%DISTDIR%\data" >nul 2>nul

echo @echo off > "%DISTDIR%\安装到桌面.bat"
echo chcp 65001 ^>nul >> "%DISTDIR%\安装到桌面.bat"
echo cd /d "%%~dp0" >> "%DISTDIR%\安装到桌面.bat"
echo cscript //nologo "..\创建桌面快捷方式.vbs" 2^>nul >> "%DISTDIR%\安装到桌面.bat"
echo start "" "%%~dp0外贸工作台.exe" >> "%DISTDIR%\安装到桌面.bat"

echo.
echo   [3/3] 检测 Inno Setup 6 以生成标准安装向导 (.exe) ...
set "ISCC="
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if defined ISCC (
  "%ISCC%" "deploy\installer\TradeDeskCRM.iss"
  echo   [成功] 已生成标准安装包：dist\外贸工作台_Pro_Setup.exe
) else (
  echo   [提示] 本机未安装 Inno Setup 6，已跳过 Setup 向导编译；
  echo          可直接打包发送绿色商业目录：dist\外贸工作台Pro_商业版
  echo          若需单文件安装向导，请安装 Inno Setup 6 后重新双击本脚本。
)
echo.
pause
