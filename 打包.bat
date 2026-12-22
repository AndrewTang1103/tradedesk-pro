@echo off
chcp 65001 >nul
title 外贸工作台 - 打包成 exe
cd /d "%~dp0"
echo.
echo   正在把外贸工作台打包成 exe，大约需要 2 到 5 分钟，请不要关闭这个窗口。
echo.
where python >nul 2>nul
if errorlevel 1 (
  echo   [错误] 没有找到 Python。请先安装 Python 3.9 或更高版本，安装时勾选 "Add Python to PATH"。
  pause
  exit /b 1
)
python -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo   没有找到 PyInstaller，正在安装...
  python -m pip install pyinstaller
  if errorlevel 1 (
    echo   [错误] PyInstaller 安装失败，请检查网络后重试。
    pause
    exit /b 1
  )
)
echo   正在安装托盘图标和读 PDF 需要的组件（装不上也不影响打包）...
python -m pip install -q pystray pillow pypdf
call "%~dp0下载地球组件.bat"
python -m PyInstaller --noconfirm --clean InquiryCRM.spec
if errorlevel 1 (
  echo.
  echo   [错误] 打包没有成功。请把上面最后二三十行内容复制下来发给开发者。
  pause
  exit /b 1
)
if not exist "dist\InquiryCRM.exe" (
  echo   [错误] 没有生成 dist\InquiryCRM.exe。
  pause
  exit /b 1
)
copy /y "dist\InquiryCRM.exe" "外贸工作台.exe" >nul
echo.
echo   打包完成。
echo   exe 在这个文件夹里：外贸工作台.exe
echo   双击它就能用；数据保存在同一文件夹的 data 目录下。
echo.
pause
