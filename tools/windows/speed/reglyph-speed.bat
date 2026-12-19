@echo off
chcp 65001 >nul
setlocal
rem ReGlyph speed test. Put this .bat, reglyph-speed.py and the unzipped ReGlyph
rem folders (one per version) in one folder, then double-click this file.
rem To also time one of your own files, drag it onto this .bat.
set "SPEED_HOME=%~dp0"
set "SPEED_FILE=%~1"
set "EXE="
for /f "delims=" %%E in ('dir /b /s "%~dp0reglyph-core.exe" 2^>nul') do if not defined EXE set "EXE=%%E"
if not defined EXE (
  echo 找不到 ReGlyph。請把解壓後的 ReGlyph 資料夾和這個 .bat 放在同一個資料夾裡。
  pause
  exit /b 1
)
"%EXE%" -c "import runpy; runpy.run_path(r'%~dp0reglyph-speed.py', run_name='__main__')"
echo.
pause
