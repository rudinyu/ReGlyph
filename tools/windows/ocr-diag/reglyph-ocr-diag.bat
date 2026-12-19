@echo off
chcp 65001 >nul
setlocal
rem ReGlyph OCR engine diagnosis. Put this .bat and reglyph-ocr-diag.py beside an
rem unzipped ReGlyph folder (or anywhere above it), then double-click this file.
set "DIAG_HOME=%~dp0"
set "EXE="
for /f "delims=" %%E in ('dir /b /s "%~dp0reglyph-core.exe" 2^>nul') do if not defined EXE set "EXE=%%E"
if not defined EXE (
  echo 找不到 ReGlyph。請把這個 .bat 放在解壓後的 ReGlyph 資料夾旁邊。
  pause
  exit /b 1
)
"%EXE%" -c "import runpy; runpy.run_path(r'%~dp0reglyph-ocr-diag.py', run_name='__main__')"
echo.
pause
