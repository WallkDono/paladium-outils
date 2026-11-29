@echo off
chcp 65001 >nul
title Creation du .exe - Paladium Outils
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Lance d'abord installer.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --name "PaladiumOutils" ^
  --collect-submodules winrt --hidden-import pytesseract main.py
if errorlevel 1 (
  echo Echec de la creation du .exe
  pause
  exit /b 1
)
rem Copie Tesseract a cote du .exe pour avoir un dossier portable (si installe)
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  xcopy /E /I /Y /Q "C:\Program Files\Tesseract-OCR" "dist\PaladiumOutils\Tesseract-OCR" >nul
  echo Tesseract copie dans le dossier de l'app.
)
echo.
echo Termine ! L'application est dans : dist\PaladiumOutils\PaladiumOutils.exe
echo Tu peux copier tout le dossier dist\PaladiumOutils ou tu veux.
explorer dist\PaladiumOutils
pause
