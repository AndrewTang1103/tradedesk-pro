@echo off
chcp 65001 >nul
setlocal
REM 下载 3D 地球组件 CesiumJS 1.120（Apache-2.0 开源），放进 web\vendor\cesium，之后不联网也能显示地球。
REM 只需要运行一次；打包.bat 会自动调用。下载约 100 MB，只保留其中约 30 MB 的运行文件。
cd /d "%~dp0"
if exist "web\vendor\cesium\Cesium.js" (
  echo   地球组件已经有了，跳过。
  goto :eof
)
set TMPD=%TEMP%\tradedesk_cesium
if exist "%TMPD%" rmdir /s /q "%TMPD%"
mkdir "%TMPD%"
echo   正在下载地球组件（国内镜像）...
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -Uri 'https://registry.npmmirror.com/cesium/-/cesium-1.120.0.tgz' -OutFile '%TMPD%\cesium.tgz' } catch { exit 1 }"
if errorlevel 1 (
  echo   国内镜像下载失败，改用 npm 官方源...
  powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -Uri 'https://registry.npmjs.org/cesium/-/cesium-1.120.0.tgz' -OutFile '%TMPD%\cesium.tgz' } catch { exit 1 }"
)
if not exist "%TMPD%\cesium.tgz" (
  echo   [提示] 地球组件没下载下来。不影响使用：打开地球视图时会从网上临时加载。
  goto :eof
)
tar -xzf "%TMPD%\cesium.tgz" -C "%TMPD%" package/Build/Cesium package/LICENSE.md
if not exist "%TMPD%\package\Build\Cesium\Cesium.js" (
  echo   [提示] 解压失败。不影响使用：打开地球视图时会从网上临时加载。
  goto :eof
)
if not exist "web\vendor" mkdir "web\vendor"
xcopy /e /i /q /y "%TMPD%\package\Build\Cesium" "web\vendor\cesium" >nul
copy /y "%TMPD%\package\LICENSE.md" "web\vendor\cesium\LICENSE.md" >nul
rmdir /s /q "%TMPD%"
echo   地球组件已放进 web\vendor\cesium
endlocal
