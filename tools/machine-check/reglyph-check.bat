@echo off
chcp 65001 >nul
setlocal
rem ReGlyph computer check (Windows). Put this folder beside an unzipped ReGlyph folder
rem (or several versions of it), then double-click this file. To also time one of your
rem own files in the speed test, drag it onto this file.
set "CHECK_HOME=%~dp0"
set "SPEED_FILE=%~1"
set "EXE="
for /f "delims=" %%E in ('dir /b /s "%~dp0reglyph-core.exe" 2^>nul') do if not defined EXE set "EXE=%%E"
if not defined EXE (
  echo 找不到 ReGlyph。請把解壓後的 ReGlyph 資料夾和這個工具放在同一個資料夾裡。
  pause
  exit /b 1
)
echo ReGlyph 電腦檢查
echo   1  指令集與硬體（幾秒）
echo   2  辨識引擎診斷（2 到 10 分鐘以上）
echo   3  速度測試（10 到 30 分鐘）
echo   4  全部
set "CHECK_MODE=1"
set /p "CHECK_MODE=請輸入 1-4 後按 Enter（直接按 Enter 是 1）："
echo.
"%EXE%" -c "import runpy; runpy.run_path(r'%~dp0reglyph-check.py', run_name='__main__')"
echo.
pause
