@echo off
chcp 65001 >nul
title Installation - Paladium Outils
cd /d "%~dp0"
echo === Installation des dependances ===
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo Python n'est pas installe. Telecharge-le sur https://www.python.org/downloads/
  echo et coche bien "Add python.exe to PATH" pendant l'installation.
  pause
  exit /b 1
)
%PY% -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  echo Tesseract OCR detecte : OK
) else (
  echo [!] Tesseract OCR n'est pas installe.
  echo     Recommande : https://github.com/UB-Mannheim/tesseract/wiki  ^(installateur Windows^)
  echo     Sans lui, l'app utilisera l'OCR integre a Windows ^(moins precis^).
)
echo.
echo Installation terminee. Lance l'app avec lancer.bat
pause
