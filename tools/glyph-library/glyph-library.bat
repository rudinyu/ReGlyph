@echo off
chcp 65001 >nul
setlocal
rem ReGlyph glyph library (Windows). Put this folder beside an unzipped ReGlyph folder,
rem then drag a folder of scans, faxes or pictures onto this file (or double-click it
rem and type or drag the folder in). The letters OCR is sure of are kept in ReGlyph's
rem data folder on this computer (%LOCALAPPDATA%\ReGlyph\glyphs).
set "GL_HOME=%~dp0"
set "GL_DIR=%~1"
set "EXE="
for /f "delims=" %%E in ('dir /b /s "%~dp0reglyph-core.exe" 2^>nul') do if not defined EXE set "EXE=%%E"
if not defined EXE (
  echo 找不到 ReGlyph。請把解壓後的 ReGlyph 資料夾和這個工具放在同一個資料夾裡。
  pause
  exit /b 1
)
echo ReGlyph 字形庫：讀資料夾裡的掃描檔、傳真和圖片，保留辨識有把握的字形。
echo 使用：%EXE%
echo.
if not defined GL_DIR (
  echo 請輸入要讀的資料夾（也可以把資料夾拖進這個視窗），再按 Enter：
  set /p "GL_DIR="
)
if not defined GL_DIR (
  echo 沒有指定資料夾。
  pause
  exit /b 1
)
set GL_DIR=%GL_DIR:"=%
echo.
"%EXE%" -c "import os, runpy, sys; sys.argv = ['build_glyphs.py', os.environ['GL_DIR']]; runpy.run_path(os.path.join(os.environ['GL_HOME'], 'build_glyphs.py'), run_name='__main__')"
echo.
pause
