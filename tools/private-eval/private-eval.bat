@echo off
chcp 65001 >nul
setlocal
rem ReGlyph private test set (Windows). Put this folder beside an unzipped ReGlyph
rem folder, then double-click this file. It reads your record of corrections again
rem with that ReGlyph and writes a report in this folder. To use an exported record,
rem drag reglyph-corrections.zip onto this file, or put it in this folder.
set "PE_HOME=%~dp0"
set "PE_DATA=%~1"
set "EXE="
for /f "delims=" %%E in ('dir /b /s "%~dp0reglyph-core.exe" 2^>nul') do if not defined EXE set "EXE=%%E"
if not defined EXE (
  echo 找不到 ReGlyph。請把解壓後的 ReGlyph 資料夾和這個工具放在同一個資料夾裡。
  pause
  exit /b 1
)
echo ReGlyph 私人測試集：用目前的 ReGlyph 重讀你修正過的行，算錯誤率。
echo 使用：%EXE%
echo.
"%EXE%" -c "import os, runpy, sys; d = os.environ.get('PE_DATA'); sys.argv = ['private_eval.py', '--reports', os.environ['PE_HOME']] + ([d] if d else []); runpy.run_path(os.path.join(os.environ['PE_HOME'], 'private_eval.py'), run_name='__main__')"
echo.
pause
